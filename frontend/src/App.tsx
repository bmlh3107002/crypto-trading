import { useCallback, useState } from "react";
import { useTranslation } from "react-i18next";
import { api } from "./api/client";
import { Header } from "./components/layout/Header";
import { Sidebar } from "./components/layout/Sidebar";
import { ErrorState, LoadingState } from "./components/ui/StateView";
import { useAuth } from "./hooks/useAuth";
import { usePolling } from "./hooks/usePolling";
import { usePage } from "./hooks/usePage";
import { useTheme } from "./hooks/useTheme";
import { AccountPage } from "./pages/AccountPage";
import { BotPage } from "./pages/BotPage";
import { LoginPage } from "./pages/LoginPage";
import { MarketPage } from "./pages/MarketPage";
import { OrchestratorPage } from "./pages/OrchestratorPage";
import { OverviewPage } from "./pages/OverviewPage";
import { ReviewPage } from "./pages/ReviewPage";
import { RiskPage } from "./pages/RiskPage";

export default function App() {
  const { t } = useTranslation();
  const auth = useAuth();
  const s = auth.state;
  if (s.status === "loading") {
    return (
      <div className="login">
        <LoadingState label={t("auth.loading")} />
      </div>
    );
  }
  if (s.status === "error") {
    return (
      <div className="login">
        <ErrorState
          title={t("auth.loadError")}
          description={t("auth.loadErrorDesc")}
          retryLabel={t("common.retry")}
          onRetry={() => void auth.reload()}
        />
      </div>
    );
  }
  if (s.status === "anonymous") return <LoginPage onLoggedIn={auth.onLoggedIn} />;
  return <AuthedApp onLogout={() => void auth.logout()} />;
}

/** Chỉ dựng (và bắt đầu polling) khi đã đăng nhập. */
function AuthedApp({ onLogout }: { onLogout: () => void }) {
  const status = usePolling(api.status, 5_000, 20_000);
  const safety = usePolling(api.safety, 10_000, 40_000);
  const { theme, toggle } = useTheme();
  const page = usePage();
  const [menuOpen, setMenuOpen] = useState(false);
  const closeMenu = useCallback(() => setMenuOpen(false), []);
  const refresh = useCallback(() => {
    void status.refresh();
    void safety.refresh();
  }, [status, safety]);

  return (
    <div className="app">
      <Sidebar page={page} open={menuOpen} onClose={closeMenu} connection={status.connection} />
      <div className="main">
        <Header
          connection={status.connection}
          env={status.data?.binance_env ?? null}
          theme={theme}
          onToggleTheme={toggle}
          onOpenMenu={() => setMenuOpen(true)}
          onLogout={onLogout}
        />
        <main>
          {page === "market" && <MarketPage status={status.data} theme={theme} />}
          {page === "bot" && <BotPage safety={safety.data} onChanged={refresh} />}
          {page === "orders" && (
            <AccountPage
              botEnv={status.data?.binance_env ?? null}
              telegram={(!status.stale && status.data?.telegram) || null}
            />
          )}
          {page === "journal" && <ReviewPage />}
          {page === "risk" && <RiskPage />}
          {page === "orchestrator" && <OrchestratorPage />}
          {page === "overview" && <OverviewPage status={status} safety={safety} refresh={refresh} />}
        </main>
      </div>
    </div>
  );
}
