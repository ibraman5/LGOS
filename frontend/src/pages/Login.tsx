import { useState, type FormEvent } from "react";
import { Landmark } from "lucide-react";
import { api, describeError } from "../api";
import { useAuth } from "../auth";
import { useI18n } from "../i18n";
import { Field } from "../ui";

export default function Login() {
  const { t, locale, setLocale } = useI18n();
  const { refresh } = useAuth();
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [code, setCode] = useState("");
  const [mfa, setMfa] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      if (!mfa) {
        const r = await api<{ mfa_required: boolean }>("/api/auth/login", { body: { username, password } });
        if (r.mfa_required) { setMfa(true); return; }
      } else {
        await api("/api/auth/mfa", { body: { code } });
      }
      await refresh();
    } catch (err) {
      setError(describeError(err));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="login">
      <form className="card" onSubmit={submit}>
        <div className="row spread">
          <div className="row"><div className="brand-mark"><Landmark size={19} /></div><div><h1 style={{ fontSize: 17 }}>{t("app_name")}</h1><div className="faint small">LGOS</div></div></div>
          <button type="button" className="btn sm" onClick={() => setLocale(locale === "ar" ? "en" : "ar")}>{t("language")}</button>
        </div>
        <div className="notice">
          <div className="small"><strong>{t("demo_sign_in_hint")}</strong></div>
          <div className="small">{t("demo_password_hint")}</div>
        </div>
        {!mfa ? (
          <>
            <Field label={t("username")}><input autoComplete="username" value={username} onChange={(e) => setUsername(e.target.value)} required autoFocus /></Field>
            <Field label={t("password")}><input type="password" autoComplete="current-password" value={password} onChange={(e) => setPassword(e.target.value)} required /></Field>
          </>
        ) : (
          <Field label={t("mfa_code")}><input inputMode="numeric" autoComplete="one-time-code" value={code} onChange={(e) => setCode(e.target.value)} required autoFocus /></Field>
        )}
        {error && <div className="notice bad">{error}</div>}
        <button className="btn primary" disabled={busy} style={{ justifyContent: "center" }}>{mfa ? t("verify") : t("sign_in")}</button>
      </form>
    </div>
  );
}
