import Link from 'next/link'

export default function SignupPage() {
  return <main className="flex min-h-screen items-center justify-center bg-slate-50 px-4">
    <div className="max-w-sm rounded-xl border border-slate-200 bg-white p-6">
      <h1 className="text-xl font-semibold text-slate-900">Invitation required</h1>
      <p className="my-4 text-sm text-slate-600">Public registration is unavailable. Contact the person who invited you to arrange access.</p>
      <Link href="/login" className="text-sm font-semibold text-indigo-700 underline">Return to login</Link>
    </div>
  </main>
}
