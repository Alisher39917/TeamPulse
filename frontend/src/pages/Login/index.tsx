import { useEffect, useState } from "react";
import { motion } from "motion/react";
import { Lock, User, Loader2, Eye, EyeOff } from "lucide-react";
import { adminLogin, authCheck } from "../../api/endpoints";

export default function LoginPage() {
  const [adminId, setAdminId] = useState("");
  const [password, setPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [loading, setLoading] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  // Only skip the form if the SERVER says the session is valid.
  useEffect(() => {
    let alive = true;
    authCheck().then((ok) => {
      if (alive && ok) window.location.replace("/overview");
    });
    return () => { alive = false; };
  }, []);

  const handleAdminLogin = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!adminId.trim() || !password.trim()) return;

    setLoading(true);
    setErr(null);

    const res = await adminLogin(adminId, password);

    setLoading(false);

    if (res.ok) {
      window.location.href = "/overview"; // full reload so the session is re-checked
    } else {
      setErr(res.error);
    }
  };

  return (
    <div className="flex min-h-screen bg-navy-900 text-slate-200">
      {/* Left side: Branding */}
      <div className="hidden w-1/2 flex-col justify-between bg-navy-800 p-12 lg:flex border-r border-navy-600 relative overflow-hidden">
        <div className="relative z-10">
          <div className="flex items-center gap-3 mb-8">
            <div className="grid h-10 w-10 place-items-center rounded-xl bg-accent-500 font-black text-white text-lg">
              TP
            </div>
            <span className="text-2xl font-semibold tracking-tight">Team Pulse</span>
          </div>
          <h1 className="mt-20 text-4xl font-bold leading-tight">
            Admin Portal.<br />
            <span className="text-accent-400">Enterprise Access.</span>
          </h1>
          <p className="mt-4 max-w-md text-slate-400">
            Sign in with your administrator credentials to manage workspace connections and view global analytics.
          </p>
        </div>
        <div className="relative z-10 text-sm text-slate-500">
          © {new Date().getFullYear()} Team Pulse. All rights reserved.
        </div>
        <div className="absolute -bottom-40 -left-40 h-96 w-96 rounded-full bg-accent-500/20 blur-[100px]" />
      </div>

      {/* Right side: Login Form */}
      <div className="flex w-full items-center justify-center p-8 lg:w-1/2">
        <motion.div
          initial={{ opacity: 0, y: 20 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ duration: 0.5 }}
          className="w-full max-w-md"
        >
          <div className="mb-8 text-center lg:text-left">
            <h2 className="text-2xl font-semibold text-slate-100">Admin Sign In</h2>
            <p className="mt-2 text-sm text-slate-400">Enter your credentials to access the dashboard.</p>
          </div>

          {err && (
            <div className="mb-4 rounded-xl border border-red-500/30 bg-red-500/10 px-4 py-3 text-sm text-red-300">
              {err}
            </div>
          )}

          <form onSubmit={handleAdminLogin} className="space-y-4">
            <div>
              <label className="mb-1 block text-xs uppercase tracking-widest text-slate-500">Admin ID</label>
              <div className="relative">
                <div className="pointer-events-none absolute inset-y-0 left-0 flex items-center pl-3 text-slate-500">
                  <User size={18} />
                </div>
                <input
                  type="text"
                  style={{ paddingLeft: "2.5rem" }}
                  className="input w-full"
                  placeholder="Enter Admin ID"
                  value={adminId}
                  onChange={(e) => setAdminId(e.target.value)}
                  required
                />
              </div>
            </div>

            <div>
              <label className="mb-1 block text-xs uppercase tracking-widest text-slate-500">Password</label>
              <div className="relative">
                <div className="pointer-events-none absolute inset-y-0 left-0 flex items-center pl-3 text-slate-500">
                  <Lock size={18} />
                </div>
                <input
                  type={showPassword ? "text" : "password"}
                  style={{ paddingLeft: "2.5rem", paddingRight: "2.5rem" }}
                  className="input w-full"
                  placeholder="Enter password"
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  required
                />
                <button
                  type="button"
                  onClick={() => setShowPassword(!showPassword)}
                  className="absolute inset-y-0 right-0 flex items-center pr-3 text-slate-500 hover:text-slate-300 transition-colors"
                >
                  {showPassword ? <EyeOff size={18} /> : <Eye size={18} />}
                </button>
              </div>
            </div>

            <button
              type="submit"
              disabled={loading || !adminId || !password}
              className="btn-primary mt-2 flex w-full justify-center py-3"
            >
              {loading ? <Loader2 size={20} className="animate-spin" /> : "Access Dashboard"}
            </button>
          </form>

          <p className="mt-8 text-center text-xs text-slate-500">
            Protected by Team Pulse Security. Unauthorized access is prohibited.
          </p>
        </motion.div>
      </div>
    </div>
  );
}