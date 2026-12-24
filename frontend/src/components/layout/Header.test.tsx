import { render, screen } from "@testing-library/react";
import { expect, it } from "vitest";
import "../../i18n";
import type { BinanceEnv } from "../../api/client";
import { Header } from "./Header";

const show = (env: BinanceEnv | null) =>
  render(
    <Header connection="live" env={env} theme="dark" onToggleTheme={() => {}} onOpenMenu={() => {}} onLogout={() => {}} />,
  );

it.each([
  ["TESTNET", "Bot: tiền giả", "gold"],
  ["MAINNET", "Bot: sàn thật", "loss"],
] as const)("%s: nhãn nói rõ bot đang dùng tiền nào", (env, text, tone) => {
  show(env);
  expect(screen.getByText(text)).toHaveClass(`badge--${tone}`);
  expect(screen.queryByText(env)).toBeNull();
});

it("chưa biết môi trường thì không ghi nhãn nào", () => {
  show(null);
  expect(screen.queryByText(/^Bot:/)).toBeNull();
});
