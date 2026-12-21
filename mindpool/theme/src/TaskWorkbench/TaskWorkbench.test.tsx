import { describe, expect, it, vi, beforeEach } from "vitest";
import { render, screen, waitFor, fireEvent } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { App } from "antd";
import type { ReactNode } from "react";

const list = vi.fn();
const submit = vi.fn();
const blob = vi.fn();

vi.mock("@/layouts/PageShell", () => ({
  default: ({ title, children }: { title: string; children: ReactNode }) => (
    <div>
      <h1>{title}</h1>
      {children}
    </div>
  ),
}));
vi.mock("@/context/AgentContext", () => ({
  useAgent: () => ({
    agents: [{ agent_id: "a1", state: "running", name: "Writer" }],
    activeAgentId: "a1",
  }),
  selectEnabledExperts: (agents: Array<{ state: string }>) =>
    agents.filter((a) => a.state === "running"),
}));
vi.mock("@/api/modules/octopThreads", async (orig) => ({
  ...(await orig<typeof import("@/api/modules/octopThreads")>()),
  octopThreadsApi: { list: (...args: unknown[]) => list(...args) },
}));
vi.mock("@/api/request", () => ({
  requestBlob: (...args: unknown[]) => blob(...args),
}));
vi.mock("@/utils/saveBlobAsFile", () => ({ saveBlobAsFile: vi.fn() }));
vi.mock("./submitTask", () => ({
  submitTask: (...args: unknown[]) => submit(...args),
}));

import TaskWorkbenchPage from "./index";

function renderPage() {
  return render(
    <MemoryRouter>
      <App>
        <TaskWorkbenchPage />
      </App>
    </MemoryRouter>,
  );
}

beforeEach(() => {
  list.mockReset();
  submit.mockReset();
  blob.mockReset();
});

describe("TaskWorkbenchPage", () => {
  it("shows tasks by status and their deliverables", async () => {
    list.mockResolvedValue([
      {
        thread_id: "t1",
        title: "写周报",
        channel_type: "dashboard",
        session_key: "s",
        last_active: 2,
        created_at: 1,
        has_messages: true,
        artifact_refs: [{ path: "/w/outbound/weekly.docx", agent_id: "a1" }],
      },
      {
        thread_id: "t2",
        title: "竞品调研",
        channel_type: "dashboard",
        session_key: "s",
        last_active: 3,
        created_at: 1,
        has_messages: false,
        turn_active: true,
      },
    ]);
    renderPage();
    expect(await screen.findByText("竞品调研")).toBeTruthy();
    expect(screen.getAllByText("写周报").length).toBeGreaterThan(0);
    expect(screen.getByText("weekly.docx")).toBeTruthy();
    expect(screen.getByText("mindpool.home.columns.running")).toBeTruthy();
    expect(list).toHaveBeenCalledWith("a1", 100);
  });

  it("hands a typed task to the expert", async () => {
    list.mockResolvedValue([]);
    submit.mockResolvedValue({ threadId: "new" });
    renderPage();
    const box = await screen.findByPlaceholderText("mindpool.home.placeholder");
    fireEvent.change(box, { target: { value: "整理客户名单" } });
    fireEvent.click(
      screen.getByRole("button", { name: /mindpool\.home\.submit/ }),
    );
    await waitFor(() =>
      expect(submit).toHaveBeenCalledWith("a1", "整理客户名单"),
    );
  });
});
