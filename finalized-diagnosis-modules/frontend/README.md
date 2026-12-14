# Haven UI and UX handoff

This package contains the interactive website source for the patient and clinician experiences, plus the backend integration contract.

## Open the prototype locally

1. Extract this ZIP and open a terminal inside the `Haven-UI-UX` folder.
2. Start the local server. On Windows with Python installed, run:

   ```powershell
   py -m http.server 8000 --bind 127.0.0.1 --directory dist
   ```

   On macOS or Linux, run:

   ```sh
   python3 -m http.server 8000 --bind 127.0.0.1 --directory dist
   ```

3. Open http://127.0.0.1:8000 in your browser.
4. Create a fictional account using the demo password shown on the sign-up screen. See the walkthrough in `BACKEND_HANDOFF.md` to test the shared patient and clinician case.

The prototype uses browser-local demo records. It does not use a live clinical or account backend.

## Use these files

- `dist/` contains the HTML, CSS, JavaScript, logo, and illustration assets for the complete website.
- `BACKEND_HANDOFF.md` explains the patient-to-clinician workflow, integration endpoints, and the frontend modules.
- `dist/workflow.js` is the starting point for wiring the workflow service to backend APIs.
- [Editable Figma design reference](https://www.figma.com/design/tE1L2UrWh5GPm6alBZcnJt) is the earlier design reference. Ask the file owner for access if needed. The website in this package includes the later workflow updates.
