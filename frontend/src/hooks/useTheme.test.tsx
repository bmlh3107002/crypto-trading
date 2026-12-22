import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useEffect } from "react";
import { expect, it } from "vitest";
import { useTheme, type Theme } from "./useTheme";

it("đổi nền: thành phần con (biểu đồ) đọc được nền MỚI trong effect của nó", async () => {
  const seen: string[] = [];
  function Child({ theme }: { theme: Theme }) {
    useEffect(() => {
      seen.push(`${theme}:${document.documentElement.dataset.theme}`);
    }, [theme]);
    return null;
  }
  function Parent() {
    const { theme, toggle } = useTheme();
    return (
      <>
        <button onClick={toggle}>đổi</button>
        <Child theme={theme} />
      </>
    );
  }
  render(<Parent />);
  await userEvent.click(screen.getByRole("button"));
  await userEvent.click(screen.getByRole("button"));
  expect(seen).toEqual(["dark:dark", "light:light", "dark:dark"]);
});
