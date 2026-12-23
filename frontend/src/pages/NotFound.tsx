import { Link } from 'react-router'

export default function NotFound() {
  return (
    <div className="py-20">
      <div className="eyebrow">404</div>
      <h1 className="display mt-2 text-[40px] text-ink">This page does not exist</h1>
      <p className="mt-3 text-ink-2">The link may be out of date, or the item may have been deleted.</p>
      <Link to="/" className="link mt-6 inline-block">Back to the overview</Link>
    </div>
  )
}
