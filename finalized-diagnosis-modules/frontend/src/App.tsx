import { ReactNode } from 'react'
import { Navigate, Route, Routes } from 'react-router-dom'
import { homeFor, useAuth } from './auth'
import { Role } from './api'
import { Shell } from './components/Shell'
import { PageLoading } from './components/ui'
import Welcome from './pages/Welcome'
import { SignIn, SignUp } from './pages/Auth'
import Home from './pages/Home'
import { AssessmentIntro, Assessment } from './pages/Assessment'
import Results from './pages/Results'
import { PlanPreparing, Plan } from './pages/Plan'
import Therapy from './pages/Therapy'
import { TherapySession, TherapySummary } from './pages/TherapySession'
import CrisisPage from './pages/CrisisPage'
import { Profile } from './pages/Misc'
import { Activities, ActivityCategory } from './pages/Activities'
import { Progress } from './pages/Progress'
import { SessionFeedback } from './pages/Feedback'
import { Checkin } from './pages/Checkin'
import { Journal } from './pages/Journal'
import { Talk } from './pages/Talk'
import { ReviewProgress } from './pages/ReviewProgress'
import { ReviewHome, ReviewPatients, ReviewCase } from './pages/ReviewLists'
import { ReviewAssessment } from './pages/ReviewAssessment'
import { ReviewPlan, ReviewSession } from './pages/ReviewPlan'

function Guard({ role, children }: { role?: Role; children: ReactNode }) {
  const { user, ready } = useAuth()
  if (!ready) return <Shell variant="public" tabs={false}><PageLoading /></Shell>
  if (!user) return <Navigate to="/signin" replace />
  if (role && user.role !== role) return <Navigate to={homeFor(user)} replace />
  return <>{children}</>
}
const P = ({ children }: { children: ReactNode }) => <Guard role="patient">{children}</Guard>
const C = ({ children }: { children: ReactNode }) => <Guard role="clinician">{children}</Guard>

function Root() {
  const { user, ready } = useAuth()
  if (!ready) return <Shell variant="public" tabs={false}><PageLoading /></Shell>
  return <Navigate to={user ? homeFor(user) : '/welcome'} replace />
}

export default function App() {
  return (
    <Routes>
      <Route path="/" element={<Root />} />
      <Route path="/welcome" element={<Welcome />} />
      <Route path="/signin" element={<SignIn />} />
      <Route path="/signup" element={<SignUp />} />

      <Route path="/home" element={<P><Home /></P>} />
      <Route path="/assessment/intro" element={<P><AssessmentIntro /></P>} />
      <Route path="/assessment" element={<P><Assessment /></P>} />
      <Route path="/assessment/results" element={<P><Results /></P>} />
      <Route path="/plan/preparing" element={<P><PlanPreparing /></P>} />
      <Route path="/plan" element={<P><Plan /></P>} />
      <Route path="/therapy" element={<P><Therapy /></P>} />
      <Route path="/therapy/session/:id" element={<P><TherapySession /></P>} />
      <Route path="/therapy/session/:id/summary" element={<P><TherapySummary /></P>} />
      <Route path="/therapy/session/:id/feedback" element={<P><SessionFeedback /></P>} />
      <Route path="/checkin" element={<P><Checkin /></P>} />
      <Route path="/activities/:key" element={<P><ActivityCategory /></P>} />
      <Route path="/journal" element={<P><Journal /></P>} />
      <Route path="/talk" element={<P><Talk /></P>} />
      <Route path="/crisis" element={<P><CrisisPage /></P>} />
      <Route path="/activities" element={<P><Activities /></P>} />
      <Route path="/progress" element={<P><Progress /></P>} />
      <Route path="/profile" element={<Guard><Profile /></Guard>} />

      <Route path="/review" element={<C><ReviewHome /></C>} />
      <Route path="/review/patients" element={<C><ReviewPatients /></C>} />
      <Route path="/review/patients/:pid" element={<C><ReviewCase /></C>} />
      <Route path="/review/patients/:pid/progress" element={<C><ReviewProgress /></C>} />
      <Route path="/review/assessments/:id" element={<C><ReviewAssessment /></C>} />
      <Route path="/review/patients/:pid/plan" element={<C><ReviewPlan /></C>} />
      <Route path="/review/sessions/:id" element={<C><ReviewSession /></C>} />
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  )
}
