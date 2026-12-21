import { describe, expect, it, vi, beforeEach } from "vitest";
import { render, screen, waitFor, fireEvent } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { App } from "antd";
import type { ReactNode } from "react";

const api = {
  status: vi.fn(),
  projects: vi.fn(),
  project: vi.fn(),
  turns: vi.fn(),
  results: vi.fn(),
  rewind: vi.fn(),
  open: vi.fn(),
};
const list = vi.fn();
const submit = vi.fn();

vi.mock("@/layouts/PageShell", () => ({
  default: ({ title, children }: { title: string; children: ReactNode }) => (
    <div>
      <h1>{title}</h1>
      {children}
    </div>
  ),
}));
vi.mock("@/api/modules/octopThreads", async (orig) => ({
  ...(await orig<typeof import("@/api/modules/octopThreads")>()),
  octopThreadsApi: { list: (...args: unknown[]) => list(...args) },
}));
vi.mock("../mindpool/api", () => ({
  workApi: new Proxy(
    {},
    { get: (_t, k: string) => (...args: unknown[]) => (api as Record<string, (...a: unknown[]) => unknown>)[k](...args) },
  ),
}));
vi.mock("../TaskWorkbench/submitTask", () => ({
  submitTask: (...args: unknown[]) => submit(...args),
}));

import ProjectsPage from "./index";

const project = {
  project_id: "p1",
  name: "合同评审",
  path: "/Users/me/合同评审",
  agent_id: "a1",
  alias: "P-1",
  created_at: 1,
  folder_exists: true,
  agent_state: "running",
};

beforeEach(() => {
  Object.values(api).forEach((f) => f.mockReset());
  list.mockReset();
  submit.mockReset();
  api.projects.mockResolvedValue([project]);
  api.project.mockResolvedValue({
    ...project,
    overview: {
      scanned_at: 1,
      entries: [{ path: "docs", type: "dir", depth: 1 }],
      file_count: 3,
      dir_count: 1,
      total_size: 2048,
      kinds: { 文档: 2, 表格: 1 },
      key_files: ["需求说明.docx"],
      truncated: false,
    },
  });
  api.turns.mockResolvedValue([
    {
      thread_id: "t1",
      message_id: "m1",
      at: 1797800000,
      reverted: false,
      title: "写实施计划",
      agent_id: "a1",
      files: [{ path: "/Users/me/合同评审/docs/plan.md", rel: "docs/plan.md", op: "added" }],
    },
  ]);
  api.results.mockResolvedValue([
    {
      path: "docs/plan.md",
      name: "plan.md",
      size: 120,
      mtime: 1797800000,
      op: "added",
      thread_id: "t1",
      message_id: "m1",
      thread_title: "写实施计划",
    },
  ]);
  list.mockResolvedValue([]);
});

function renderAt(status: string) {
  api.status.mockResolvedValue({
    role: "work",
    server_url: "https://ai.example.com",
    status,
    user: { label: "alice" },
    device: {},
    pending: null,
    policy: null,
    last_sync_at: 0,
    last_error: "",
    events_sent: 0,
  });
  return render(
    <MemoryRouter initialEntries={["/projects/p1"]}>
      <App>
        <Routes>
          <Route path="/projects/:projectId" element={<ProjectsPage />} />
        </Routes>
      </App>
    </MemoryRouter>,
  );
}

describe("ProjectsPage", () => {
  it("shows the overview, results and an enabled start button when connected", async () => {
    renderAt("enrolled");
    expect(await screen.findByText("需求说明.docx", { exact: false })).toBeTruthy();
    expect(screen.getAllByText("plan.md").length).toBeGreaterThan(0);
    fireEvent.change(screen.getByRole("textbox"), { target: { value: "写一份计划" } });
    await waitFor(() =>
      expect(
        (screen.getByRole("button", { name: /开始|Start|projects\.ask/ }) as HTMLButtonElement).disabled,
      ).toBe(false),
    );
  });

  it("blocks new turns while offline", async () => {
    renderAt("offline");
    await screen.findByText("需求说明.docx", { exact: false });
    fireEvent.change(screen.getByRole("textbox"), { target: { value: "写一份计划" } });
    await waitFor(() =>
      expect(
        (screen.getByRole("button", { name: /开始|Start|projects\.ask/ }) as HTMLButtonElement).disabled,
      ).toBe(true),
    );
  });
});
