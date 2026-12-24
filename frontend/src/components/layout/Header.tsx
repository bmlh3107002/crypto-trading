import { LogOut, Menu, Moon, Sun } from "lucide-react";
import { useTranslation } from "react-i18next";
import type { BinanceEnv } from "../../api/client";
import type { Theme } from "../../hooks/useTheme";
import type { ConnectionState } from "../../lib/connection";
import { Badge } from "../ui/Badge";
import { IconButton } from "../ui/Button";
import { connectionTone } from "./Sidebar";

export function Header({
  connection,
  env,
  theme,
  onToggleTheme,
  onOpenMenu,
  onLogout,
}: {
  connection: ConnectionState;
  env: BinanceEnv | null;
  theme: Theme;
  onToggleTheme: () => void;
  onOpenMenu: () => void;
  onLogout: () => void;
}) {
  const { t } = useTranslation();
  return (
    <header className="header">
      <div className="header__ticker">
        <span className="header__show-sm">
          <IconButton label={t("nav.openMenu")} onClick={onOpenMenu}>
            <Menu size={18} aria-hidden="true" />
          </IconButton>
        </span>
        {env && <Badge tone={env === "MAINNET" ? "loss" : "gold"}>{t(`botEnv.${env}`)}</Badge>}
      </div>
      <div className="header__actions">
        <span className={`sidebar__status tone-${connectionTone[connection]}`}>
          <span className="dot" aria-hidden="true" />
          {t(`connection.${connection}`)}
        </span>
        <IconButton label={theme === "dark" ? t("theme.toLight") : t("theme.toDark")} onClick={onToggleTheme}>
          {theme === "dark" ? <Sun size={17} aria-hidden="true" /> : <Moon size={17} aria-hidden="true" />}
        </IconButton>
        <IconButton label={t("auth.logout")} onClick={onLogout}>
          <LogOut size={17} aria-hidden="true" />
        </IconButton>
      </div>
    </header>
  );
}
