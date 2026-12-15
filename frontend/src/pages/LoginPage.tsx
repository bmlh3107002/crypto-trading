import { LogIn } from "lucide-react";
import { useState, type FormEvent } from "react";
import { useTranslation } from "react-i18next";
import { ApiError, api } from "../api/client";
import { Logo } from "../components/layout/Logo";
import { Button } from "../components/ui/Button";
import { Field } from "../components/ui/Field";

type ErrorKey = "unauthorized" | "locked" | "forbidden" | "validation" | "network" | "server" | "conflict";

/** Đăng nhập một mật khẩu (SEC-01). Mật khẩu chỉ nằm trong ô nhập, xóa ngay sau khi gửi. */
export function LoginPage({ onLoggedIn }: { onLoggedIn: () => void }) {
  const { t } = useTranslation();
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<ErrorKey | null>(null);

  async function submit(e: FormEvent) {
    e.preventDefault();
    if (!password || busy) return;
    setBusy(true);
    setError(null);
    try {
      await api.login(password);
      setPassword("");
      onLoggedIn();
    } catch (err) {
      setPassword("");
      setError(err instanceof ApiError ? (err.kind as ErrorKey) : "server");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="login">
      <form className="login__card" onSubmit={(e) => void submit(e)}>
        <Logo />
        <h1 className="login__title">{t("auth.title")}</h1>
        <p className="login__desc">{t("auth.desc")}</p>
        {error && (
          <div className="banner banner--error" role="alert">
            <span className="banner__body">{t(`auth.error.${error}`)}</span>
          </div>
        )}
        <Field
          label={t("auth.password")}
          type="password"
          autoComplete="current-password"
          value={password}
          onChange={(e) => setPassword(e.target.value)}
          required
          autoFocus
        />
        <Button
          type="submit"
          variant="primary"
          disabled={busy || !password}
          icon={<LogIn size={16} aria-hidden="true" />}
        >
          {t("auth.submit")}
        </Button>
      </form>
    </div>
  );
}
