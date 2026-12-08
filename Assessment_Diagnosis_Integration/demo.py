"""Run from the unpacked folder. Default demo needs no API key."""
import argparse
import os
from getpass import getpass
from pathlib import Path
from time import sleep

from assessment_component import AssessmentService
from assessment_component.evaluate import evaluate
from assessment_component.gemini_profile import GeminiAssessmentService
from assessment_component.harness.providers import InteractiveDeadlineExceeded
from assessment_component.service import AssessmentProviderUnavailable


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live",action="store_true",help="Type fictional replies and use a live model")
    parser.add_argument("--optimized", action="store_true", help="Use the optimized Gemini assessment profile")
    parser.add_argument("--storage",type=Path,default=Path("demo_sessions"))
    parser.add_argument("--resume", metavar="SESSION_ID", help="Continue a saved interview")
    args = parser.parse_args()
    name, age = "Alex", 30
    if args.live and not args.resume:
        name = input("Name or nickname for this test: ").strip()
        while not name:
            name = input("Please enter a name or nickname: ").strip()
        while True:
            try:
                age = int(input("Adult age for this test (18+): "))
            except ValueError:
                age = 0
            if age >= 18:
                break
            print("Please enter a whole number of 18 or older.")

    service_type = GeminiAssessmentService if args.optimized else AssessmentService
    key_name = "GEMINI_API_KEY" if args.optimized else "NVIDIA_API_KEY"
    if args.live and not os.getenv(key_name):
        os.environ[key_name] = getpass(f"{key_name} (hidden): ").strip()
    service = service_type(args.storage, mock=not args.live)
    session_id = args.resume
    scripted = iter(["I've felt low for three weeks.", "I missed a shift because I couldn't concentrate."])

    recoverable_errors = (InteractiveDeadlineExceeded, AssessmentProviderUnavailable)

    def with_retry(operation):
        for delay in (2, 5, 10):
            try:
                return operation()
            except recoverable_errors as error:
                if not args.live or not session_id:
                    raise
                reason = ("The model timed out" if isinstance(error, InteractiveDeadlineExceeded)
                          else "The model is temporarily unavailable")
                print(f"{reason}. Retrying with your saved reply in {delay} seconds.", flush=True)
            sleep(delay)
            operation = lambda: service.get_session(session_id)
        return operation()

    try:
        turn = (with_retry(lambda: service.get_session(session_id)) if session_id else
                service.start_session(fictional_name=name, age=age))
        session_id = turn["session_id"]
        while True:
            print("Interviewer:", turn["text"])
            if turn["state"] == "complete":
                break
            reply = input("Patient: ") if args.live else next(scripted)
            if not args.live:
                print("Patient:", reply)
            turn = with_retry(lambda: service.submit_reply(
                session_id, question_id=turn["question_id"], text=reply))
    except recoverable_errors:
        print("The model is still unavailable. Your progress is saved.")
        flags = (" --optimized" if args.optimized else "") + (" --live" if args.live else "")
        storage = "" if args.storage == Path("demo_sessions") else f' --storage "{args.storage}"'
        print(f"Resume: py -3.10 -B demo.py{flags} --resume {session_id}{storage}")
        raise SystemExit(1) from None
    folder = args.storage/turn["session_id"]
    print("Session folder:", folder.resolve())
    print("Output contract passed:", evaluate(folder)["passed"])


if __name__ == "__main__":
    main()
