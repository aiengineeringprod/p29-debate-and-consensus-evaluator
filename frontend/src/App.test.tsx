// @vitest-environment jsdom
import { afterEach, expect, test } from "vitest";
import { cleanup, render, screen } from "@testing-library/react";
import App from "./App";

afterEach(cleanup);

test("renders every knowledge menu and the new comparison entry without an undefined icon", () => {
  render(<App />);
  expect(screen.getByRole("button", { name: "Strategy Comparison" })).toBeDefined();
  expect(screen.getByRole("button", { name: "API Explorer" })).toBeDefined();
  expect(screen.getByRole("button", { name: "Check My Understanding" })).toBeDefined();
});
