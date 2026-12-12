import { Link } from 'react-router-dom'
import { CrisisBody } from '../components/CrisisSheet'
import { Shell } from '../components/Shell'
import { Eyebrow } from '../components/ui'

export default function CrisisPage() {
  return (
    <Shell back>
      <Eyebrow>Crisis support</Eyebrow>
      <h1>You’re not alone</h1>
      <CrisisBody full />
      <Link to="/home" className="btn text">Back to Home</Link>
    </Shell>
  )
}
