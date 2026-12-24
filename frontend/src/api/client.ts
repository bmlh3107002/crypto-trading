import type { components } from "./schema";

export type Status = components["schemas"]["Status"];
export type CandlesView = components["schemas"]["CandlesView"];
export type CandleOut = components["schemas"]["CandleOut"];
export type PositioningOut = components["schemas"]["PositioningOut"];
export type RulesOut = components["schemas"]["RulesOut"];
export type SpreadOut = components["schemas"]["SpreadOut"];
export type CalendarOut = components["schemas"]["CalendarOut"];
export type CalendarEventOut = components["schemas"]["CalendarEventOut"];
export type NewsView = components["schemas"]["NewsView"];
export type BlockHistory = components["schemas"]["BlockHistory"];
export type BlockSpan = components["schemas"]["BlockSpanOut"];
export type OrchestratorView = components["schemas"]["OrchestratorView"];
export type OrchestratorJob = components["schemas"]["JobOut"];
export type TechnicalView = components["schemas"]["TechnicalView"];
export type RegimeView = components["schemas"]["RegimeView"];
export type PositioningView = components["schemas"]["PositioningView"];
export type FedNewsView = components["schemas"]["FedNewsView"];
export type FedNewsOut = components["schemas"]["FedNewsOut"];
export type MarketView = components["schemas"]["MarketView"];
export type StrategyView = components["schemas"]["StrategyView"];
export type RiskView = components["schemas"]["RiskView"];
export type RiskProfile = components["schemas"]["RiskProfile"];
export type RiskExample = components["schemas"]["RiskExample"];
export type RiskBudget = components["schemas"]["RiskBudget"];
export type LedgerTrade = components["schemas"]["LedgerTrade"];
export type SaveRisk = components["schemas"]["SaveRisk"];
export type TradeIdea = components["schemas"]["TradeIdea"];
export type TradeMath = components["schemas"]["TradeMath"];
export type CalcView = components["schemas"]["CalcView"];
export type TradeToCheck = components["schemas"]["TradeToCheck"];
export type LedgerView = components["schemas"]["LedgerView"];
export type ReviewView = components["schemas"]["ReviewView"];
export type Review = components["schemas"]["Review"];
export type ReviewTrade = components["schemas"]["ReviewTrade"];
export type CalendarView = components["schemas"]["CalendarView"];
export type PnlDay = components["schemas"]["PnlDay"];
export type BotView = components["schemas"]["BotView"];
export type BotTrade = components["schemas"]["BotTrade"];
export type OpenTrade = components["schemas"]["OpenTrade"];
export type DemoProfile = components["schemas"]["DemoProfile"];
export type SaveDemo = components["schemas"]["SaveDemo"];
export type LossBook = components["schemas"]["LossBook"];
export type LossPeriod = components["schemas"]["LossPeriod"];
export type CheckView = components["schemas"]["CheckView"];
export type CheckFinding = components["schemas"]["Finding"];
export type AccountView = components["schemas"]["AccountView"];
export type AccountSnapshot = components["schemas"]["AccountSnapshot"];
export type AccountPosition = components["schemas"]["AccountPosition"];
export type ExitOrder = components["schemas"]["ExitOrder"];
export type EventView = components["schemas"]["EventView"];
export type EconomicEventOut = components["schemas"]["EconomicEventOut"];
export type TechnicalLevel = components["schemas"]["LevelOut"];
export type LiveView = components["schemas"]["LiveView"];
export type Timeframe = components["schemas"]["Timeframe"];
export type SafetyView = components["schemas"]["SafetyView"];
export type SafetyTransition = components["schemas"]["SafetyTransition"];
export type SafetyCommand = components["schemas"]["SafetyCommand"];
export type SafetyState = components["schemas"]["SafetyState"];
export type TradingMode = components["schemas"]["TradingMode"];
export type BinanceEnv = components["schemas"]["BinanceEnv"];
export type AuthStatus = components["schemas"]["AuthStatus"];

export type ApiErrorKind =
  | "network"
  | "unauthorized"
  | "forbidden"
  | "locked"
  | "conflict"
  | "validation"
  | "unavailable"
  | "server";

/** Lỗi đã phân loại. UI chỉ hiện thông báo i18n theo `kind`, không hiện chi tiết thô từ API. */
export class ApiError extends Error {
  constructor(
    public readonly kind: ApiErrorKind,
    public readonly status: number | null,
  ) {
    super(kind);
    this.name = "ApiError";
  }
}

type UnauthorizedListener = () => void;
const unauthorizedListeners = new Set<UnauthorizedListener>();
/** Gọi khi API trả 401 (phiên hết hạn): App chuyển về màn hình đăng nhập. */
export function onUnauthorized(fn: UnauthorizedListener): () => void {
  unauthorizedListeners.add(fn);
  return () => {
    unauthorizedListeners.delete(fn);
  };
}

export function kindFor(status: number): ApiErrorKind {
  if (status === 401) return "unauthorized";
  if (status === 403 || status === 404) return "forbidden";
  if (status === 423) return "locked";
  if (status === 409) return "conflict";
  if (status === 400 || status === 422) return "validation";
  // 503 = backend không đọc/ghi được DB (OPS-08): thao tác CHƯA có hiệu lực.
  if (status === 503) return "unavailable";
  return "server";
}

async function request<T>(path: string, init?: RequestInit, opts: { authCall?: boolean } = {}): Promise<T> {
  let res: Response;
  try {
    // Cookie phiên HttpOnly do trình duyệt tự gửi (cùng origin); JS không đọc / giữ token.
    res = await fetch(path, {
      credentials: "same-origin",
      headers: { "Content-Type": "application/json" },
      ...init,
    });
  } catch {
    throw new ApiError("network", null);
  }
  if (!res.ok) {
    const kind = kindFor(res.status);
    // Sai mật khẩu ở form đăng nhập / nhập lại cũng là 401 — không coi là hết phiên.
    if (kind === "unauthorized" && !opts.authCall) unauthorizedListeners.forEach((fn) => fn());
    throw new ApiError(kind, res.status);
  }
  return (await res.json()) as T;
}

const post = (body: unknown): RequestInit => ({ method: "POST", body: JSON.stringify(body) });

export const api = {
  me: () => request<AuthStatus>("/api/auth/me", undefined, { authCall: true }),
  login: (password: string) => request<AuthStatus>("/api/auth/login", post({ password }), { authCall: true }),
  logout: () => request<AuthStatus>("/api/auth/logout", post({})),
  reauth: (password: string) => request<AuthStatus>("/api/auth/reauth", post({ password }), { authCall: true }),
  status: () => request<Status>("/api/status"),
  candles: (symbol: string, timeframe: Timeframe) =>
    request<CandlesView>(`/api/market/candles?symbol=${symbol}&timeframe=${timeframe}&limit=500`),
  live: (symbol: string, timeframe: Timeframe) =>
    request<LiveView>(`/api/market/live?symbol=${symbol}&timeframe=${timeframe}`),
  positioning: (symbol: string) => request<PositioningOut>(`/api/market/positioning?symbol=${symbol}`),
  technical: (symbol: string) => request<TechnicalView>(`/api/analysis/technical?symbol=${symbol}`),
  marketViews: () => request<MarketView[]>("/api/market-views"),
  strategy: () => request<StrategyView>("/api/strategy"),
  events: () => request<EventView>("/api/analysis/events"),
  fedNews: () => request<FedNewsView>("/api/analysis/news"),
  positions: (symbol: string) => request<PositioningView>(`/api/analysis/positioning?symbol=${symbol}`),
  regime: (symbol: string) => request<RegimeView>(`/api/analysis/regime?symbol=${symbol}`),
  rules: (symbol: string) => request<RulesOut[]>(`/api/market/rules?symbol=${symbol}`),
  spread: (symbol: string) => request<SpreadOut>(`/api/market/spread?symbol=${symbol}`),
  calendar: () => request<CalendarOut>("/api/official/calendar?days=30"),
  news: () => request<NewsView>("/api/official/news?limit=8"),
  blockHistory: () => request<BlockHistory>("/api/blocks/history?limit=20"),
  orchestrator: () => request<OrchestratorView>("/api/orchestrator"),
  risk: () => request<RiskView>("/api/risk"),
  saveRisk: (body: SaveRisk) => request<RiskView>("/api/risk", post(body)),
  calcTrade: (body: TradeIdea) => request<CalcView>("/api/risk/calc", post(body)),
  checkTrade: (body: TradeToCheck) => request<CheckView>("/api/risk/check", post(body)),
  account: () => request<AccountView>("/api/account"),
  accountLedger: () => request<LedgerView>("/api/account/ledger"),
  accountReview: (days: number) => request<ReviewView>(`/api/account/review?days=${days}`),
  accountCalendar: () => request<CalendarView>("/api/account/calendar"),
  bot: () => request<BotView>("/api/bot"),
  saveBot: (body: SaveDemo) => request<BotView>("/api/bot/profile", post(body)),
  safety: () => request<SafetyView>("/api/safety"),
  safetyCommand: (action: SafetyCommand["action"]) => request<SafetyView>("/api/safety", post({ action })),
};
