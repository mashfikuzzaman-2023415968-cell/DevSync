/** The shared admin pieces (D287): the data table (table and phone cards, sort), the filter bar
 * (filters in the URL, clear), the cursor pager, and the reason dialog's step-up and
 * type-to-confirm (the action goes first; on STEP_UP_REQUIRED the code is asked for, confirmed
 * and the action retried once; a wrong or replayed code shows the server's words). */
import { act, fireEvent, render, renderHook, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { describe, expect, it, vi } from "vitest";
import { ReasonDialog } from "@/components/ReasonDialog";
import { Button } from "@/components/ui/Button";
import { DataTable } from "@/components/ui/DataTable";
import { FilterBar, filterQuery } from "@/components/ui/FilterBar";
import { usePager } from "@/components/ui/Pagination";
import { renderRoutes } from "@/test/render";
import { server } from "@/test/server";
import { MemoryRouter } from "react-router";
import { api } from "@/api/client";

const API = "https://testserver/api/v1";
const csrf = () =>
  http.get("*/api/v1/auth/csrf", () => {
    document.cookie = "__Host-ds_csrf=t.s; path=/; secure";
    return new HttpResponse(null, { status: 204 });
  });
const refuse = (status: number, code: string, message: string) =>
  HttpResponse.json({ error: { code, message, request_id: "r" } }, { status });

interface Row {
  id: string;
  name: string;
  amount: number;
}
const ROWS: Row[] = [
  { id: "a", name: "Inventory dashboard", amount: 2_280_000 },
  { id: "b", name: "Clinic booking", amount: 100 },
];

describe("DataTable", () => {
  it("renders a table and a phone card list, each row a named link", () => {
    const onSort = vi.fn();
    render(
      <MemoryRouter>
        <DataTable
          caption="Disputes"
          columns={[
            { key: "name", header: "Project", cell: (r: Row) => r.name, sortable: true },
            { key: "amount", header: "Amount", cell: (r: Row) => String(r.amount), numeric: true },
          ]}
          rows={ROWS}
          rowKey={(r) => r.id}
          rowHref={(r) => `/admin/disputes/${r.id}`}
          rowLabel={(r) => `Open ${r.name}`}
          card={(r) => ({ title: r.name, facts: [String(r.amount)] })}
          sort={{ key: "name", dir: "asc" }}
          onSort={onSort}
        />
      </MemoryRouter>,
    );
    expect(screen.getByRole("table", { name: "Disputes" })).toBeInTheDocument();
    expect(screen.getByRole("list", { name: "Disputes" })).toBeInTheDocument();
    const links = screen.getAllByRole("link", { name: "Open Inventory dashboard" });
    expect(links).toHaveLength(2); // the table row and the phone card
    expect(links[0]).toHaveAttribute("href", "/admin/disputes/a");
    expect(screen.getByRole("columnheader", { name: /Project/ })).toHaveAttribute(
      "aria-sort",
      "ascending",
    );
    fireEvent.click(screen.getByRole("button", { name: /Project/ }));
    expect(onSort).toHaveBeenCalledWith({ key: "name", dir: "desc" });
    expect(screen.queryByRole("button", { name: /Amount/ })).toBeNull(); // not sortable
  });
});

describe("FilterBar", () => {
  it("keeps the search in the URL and clears every filter", async () => {
    const user = userEvent.setup();
    const { router } = renderRoutes(
      [
        {
          path: "/admin/disputes",
          element: <FilterBar search={{ label: "Search projects" }} dates />,
        },
      ],
      "/admin/disputes?cursor=x",
    );
    await user.type(screen.getByRole("searchbox", { name: "Search projects" }), "Clinic{Enter}");
    await waitFor(() => {
      expect(router.state.location.search).toBe("?q=Clinic");
    });
    await user.click(screen.getByRole("button", { name: /Clear filters/ }));
    await waitFor(() => {
      expect(router.state.location.search).toBe("");
    });
  });

  it("sends only the filters that are set", () => {
    expect(filterQuery(new URLSearchParams("status=OPEN&q=&x=1"), ["status", "q"])).toBe(
      "?status=OPEN",
    );
    expect(filterQuery(new URLSearchParams(""), ["status"])).toBe("");
  });
});

describe("usePager", () => {
  it("walks forward and back, and starts again when the filters change", () => {
    const { result, rerender } = renderHook(({ k }) => usePager(k), {
      initialProps: { k: "a" },
    });
    expect(result.current.cursor).toBeNull();
    act(() => {
      result.current.next("c1");
    });
    act(() => {
      result.current.next("c2");
    });
    expect([result.current.cursor, result.current.page]).toEqual(["c2", 3]);
    act(() => {
      result.current.back();
    });
    expect(result.current.cursor).toBe("c1");
    rerender({ k: "b" });
    expect([result.current.cursor, result.current.page]).toEqual([null, 1]);
  });
});

function dialog(onSubmit: (reason: string) => Promise<unknown>, extra = {}) {
  server.use(csrf());
  return renderRoutes(
    [
      {
        path: "/",
        element: (
          <ReasonDialog
            trigger={<Button>Suspend</Button>}
            title="Suspend this account"
            description="They are signed out everywhere."
            label="Reason"
            actionLabel="Suspend"
            stepUp
            onSubmit={onSubmit}
            {...extra}
          />
        ),
      },
    ],
    "/",
  );
}

const REASON = "Repeated abuse of the dispute process.";

describe("ReasonDialog with step-up", () => {
  it("asks for a code on STEP_UP_REQUIRED, confirms it and retries the action once", async () => {
    const user = userEvent.setup();
    let calls = 0;
    let stepped = "";
    server.use(
      http.post(`${API}/admin/users/u/suspend`, () => {
        calls += 1;
        return calls === 1
          ? refuse(403, "STEP_UP_REQUIRED", "Confirm with your authenticator code to continue.")
          : HttpResponse.json({ ok: true });
      }),
      http.post(`${API}/auth/step-up`, async ({ request }) => {
        stepped = ((await request.json()) as { code: string }).code;
        return new HttpResponse(null, { status: 204 });
      }),
    );
    dialog((reason) => api("/admin/users/u/suspend", { method: "POST", body: { reason } }));
    await user.click(screen.getByRole("button", { name: "Suspend" }));
    await user.type(screen.getByRole("textbox", { name: /Reason/ }), REASON);
    await user.click(screen.getByRole("button", { name: "Suspend" }));
    const confirm = await screen.findByRole("button", { name: "Confirm and continue" });
    expect(confirm).toBeDisabled(); // six digits first
    await user.keyboard("123456");
    await user.click(confirm);
    await waitFor(() => {
      expect(screen.queryByRole("dialog")).toBeNull();
    });
    expect(stepped).toBe("123456");
    expect(calls).toBe(2);
  });

  it("shows why a code was refused and stays open", async () => {
    const user = userEvent.setup();
    server.use(
      http.post(`${API}/admin/users/u/suspend`, () =>
        refuse(403, "STEP_UP_REQUIRED", "Confirm with your authenticator code to continue."),
      ),
      http.post(`${API}/auth/step-up`, () => refuse(401, "INVALID_CODE", "That code is wrong.")),
    );
    dialog((reason) => api("/admin/users/u/suspend", { method: "POST", body: { reason } }));
    await user.click(screen.getByRole("button", { name: "Suspend" }));
    await user.type(screen.getByRole("textbox", { name: /Reason/ }), REASON);
    await user.click(screen.getByRole("button", { name: "Suspend" }));
    await screen.findByRole("button", { name: "Confirm and continue" });
    await user.keyboard("000000");
    await user.click(screen.getByRole("button", { name: "Confirm and continue" }));
    expect(await screen.findByText(/wait for the next code/)).toBeInTheDocument();
    expect(screen.getByRole("dialog")).toBeInTheDocument();
  });

  it("keeps a refusal inline and the action disabled until the phrase is typed", async () => {
    const user = userEvent.setup();
    server.use(
      http.post(`${API}/admin/users/u/suspend`, () =>
        refuse(403, "LAST_ADMIN", "The last active admin can’t be suspended."),
      ),
    );
    dialog((reason) => api("/admin/users/u/suspend", { method: "POST", body: { reason } }), {
      confirmText: "SUSPEND",
    });
    await user.click(screen.getByRole("button", { name: "Suspend" }));
    await user.type(screen.getByRole("textbox", { name: /Reason/ }), REASON);
    const action = screen.getAllByRole("button", { name: "Suspend" }).at(-1);
    expect(action).toBeDisabled();
    await user.type(screen.getByRole("textbox", { name: /Type “SUSPEND”/ }), "SUSPEND");
    expect(action).toBeEnabled();
    await user.click(action as HTMLElement);
    expect(
      await screen.findByText("The last active admin can’t be suspended."),
    ).toBeInTheDocument();
    expect(screen.getByRole("dialog")).toBeInTheDocument();
  });
});
