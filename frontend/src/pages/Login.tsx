import { useState } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import { supabase } from "../lib/supabase";

export default function Login() {
  const navigate = useNavigate();
  const [params] = useSearchParams();

  // Where the user was headed before the guard sent them here. Only
  // same-origin paths are honoured — a `next` of `https://elsewhere/...`
  // would turn this route into an open redirect off the back of a login.
  const rawNext = params.get("next");
  const next = rawNext && rawNext.startsWith("/") && !rawNext.startsWith("//") ? rawNext : "/checkin";

  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [isSignUp, setIsSignUp] = useState(false);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [message, setMessage] = useState<string | null>(null);

  async function handleAuth(e: React.FormEvent) {
    e.preventDefault();
    setLoading(true);
    setError(null);
    setMessage(null);

    try {
      if (isSignUp) {
        const { error } = await supabase.auth.signUp({
          email,
          password,
        });
        if (error) throw error;
        setMessage("Check your email for the confirmation link. Or if email confirmations are disabled in Supabase, you can log in now.");
      } else {
        const { error } = await supabase.auth.signInWithPassword({
          email,
          password,
        });
        if (error) throw error;
        navigate(next, { replace: true });
      }
    } catch (err: any) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="mx-auto max-w-sm px-5 py-16 animate-fade-up">
      <div className="panel p-8">
        <h1 className="text-2xl font-display">{isSignUp ? "Create an account" : "Welcome back"}</h1>
        <p className="text-sm text-ink-2 mt-2 leading-relaxed">
          {isSignUp
            ? "Sign up to securely save your check-ins and session data."
            : "Log in to continue your check-in."}
        </p>

        <form onSubmit={handleAuth} className="mt-8 space-y-4">
          <div>
            <label className="block text-xs font-medium text-ink-2 mb-1">Email</label>
            <input
              type="email"
              required
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              className="w-full rounded-md border border-line bg-surface px-3 py-2 text-sm text-ink outline-none focus:border-accent transition-colors"
              placeholder="you@example.com"
            />
          </div>
          <div>
            <label className="block text-xs font-medium text-ink-2 mb-1">Password</label>
            <input
              type="password"
              required
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              className="w-full rounded-md border border-line bg-surface px-3 py-2 text-sm text-ink outline-none focus:border-accent transition-colors"
              placeholder="••••••••"
            />
          </div>

          {error && <p className="text-xs text-alert">{error}</p>}
          {message && <p className="text-xs text-accent">{message}</p>}

          <button
            type="submit"
            disabled={loading}
            className="btn-primary w-full !py-2.5 mt-2"
          >
            {loading ? "Please wait..." : isSignUp ? "Sign up" : "Log in"}
          </button>
        </form>

        <p className="text-xs text-ink-3 text-center mt-6">
          {isSignUp ? "Already have an account?" : "Don't have an account?"}{" "}
          <button
            type="button"
            onClick={() => setIsSignUp(!isSignUp)}
            className="text-accent hover:text-accent-dark font-medium"
          >
            {isSignUp ? "Log in" : "Sign up"}
          </button>
        </p>
      </div>
    </div>
  );
}
