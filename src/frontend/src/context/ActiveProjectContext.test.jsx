import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";

import {
  ACTIVE_PROJECT_CLEAR_EVENT,
  ACTIVE_PROJECT_STORAGE_KEY,
  ActiveProjectProvider,
  useActiveProject,
  useOptionalActiveProject
} from "./ActiveProjectContext";

function OptionalConsumer() {
  const { activeProject, setActiveProject, clearActiveProject } = useOptionalActiveProject();
  return (
    <div>
      <span data-testid="optional-project">
        {activeProject ? `${activeProject.id}:${activeProject.name}` : "none"}
      </span>
      <button type="button" onClick={() => setActiveProject({ id: 9, name: "Noop" })}>
        Set Optional
      </button>
      <button type="button" onClick={() => clearActiveProject()}>
        Clear Optional
      </button>
    </div>
  );
}

function ProviderConsumer({ onRender }) {
  const { activeProject, setActiveProject, clearActiveProject } = useActiveProject();
  if (onRender) onRender(activeProject);
  return (
    <div>
      <span data-testid="active-project">
        {activeProject ? `${activeProject.id}:${activeProject.name}` : "none"}
      </span>
      <button type="button" onClick={() => setActiveProject({ id: 5, name: "Alpha" })}>
        Set Alpha
      </button>
      <button type="button" onClick={() => setActiveProject({ id: 5 })}>
        Set Same Id No Name
      </button>
      <button type="button" onClick={() => setActiveProject({ id: 7 })}>
        Set New Id No Name
      </button>
      <button type="button" onClick={() => setActiveProject({ id: 0, name: "Zero" })}>
        Set Zero
      </button>
      <button type="button" onClick={() => setActiveProject({ id: -2, name: "Neg" })}>
        Set Negative
      </button>
      <button type="button" onClick={() => setActiveProject({ id: "abc", name: "Bad" })}>
        Set NaN
      </button>
      <button type="button" onClick={() => setActiveProject(null)}>
        Set Null
      </button>
      <button type="button" onClick={() => clearActiveProject()}>
        Clear
      </button>
    </div>
  );
}

describe("ActiveProjectContext", () => {
  beforeEach(() => {
    window.localStorage.clear();
  });

  afterEach(() => {
    cleanup();
    vi.restoreAllMocks();
  });

  test("useOptionalActiveProject returns safe no-op defaults outside provider", () => {
    render(<OptionalConsumer />);

    expect(screen.getByTestId("optional-project")).toHaveTextContent("none");
    fireEvent.click(screen.getByRole("button", { name: "Set Optional" }));
    fireEvent.click(screen.getByRole("button", { name: "Clear Optional" }));
    expect(screen.getByTestId("optional-project")).toHaveTextContent("none");
    expect(window.localStorage.getItem(ACTIVE_PROJECT_STORAGE_KEY)).toBeNull();
  });

  test("validates positive integer IDs, preserves name on same ID, falls back when omitted, and short-circuits identical updates", () => {
    const renderSpy = vi.fn();
    const setItemSpy = vi.spyOn(Storage.prototype, "setItem");

    render(
      <ActiveProjectProvider>
        <ProviderConsumer onRender={renderSpy} />
      </ActiveProjectProvider>
    );

    expect(screen.getByTestId("active-project")).toHaveTextContent("none");

    // Set valid project { id: 5, name: "Alpha" }
    fireEvent.click(screen.getByRole("button", { name: "Set Alpha" }));
    expect(screen.getByTestId("active-project")).toHaveTextContent("5:Alpha");
    expect(JSON.parse(window.localStorage.getItem(ACTIVE_PROJECT_STORAGE_KEY))).toEqual({
      id: 5,
      name: "Alpha"
    });
    expect(setItemSpy).toHaveBeenCalledTimes(1);

    const renderCountAfterAlpha = renderSpy.mock.calls.length;

    // Identical update should short-circuit without re-render or storage write
    fireEvent.click(screen.getByRole("button", { name: "Set Alpha" }));
    expect(setItemSpy).toHaveBeenCalledTimes(1);
    expect(renderSpy.mock.calls.length).toBe(renderCountAfterAlpha);

    // Same ID with missing name preserves "Alpha" and short-circuits
    fireEvent.click(screen.getByRole("button", { name: "Set Same Id No Name" }));
    expect(screen.getByTestId("active-project")).toHaveTextContent("5:Alpha");
    expect(setItemSpy).toHaveBeenCalledTimes(1);
    expect(renderSpy.mock.calls.length).toBe(renderCountAfterAlpha);

    // Invalid IDs are ignored cleanly without corrupting state or storage
    fireEvent.click(screen.getByRole("button", { name: "Set Zero" }));
    fireEvent.click(screen.getByRole("button", { name: "Set Negative" }));
    fireEvent.click(screen.getByRole("button", { name: "Set NaN" }));
    expect(screen.getByTestId("active-project")).toHaveTextContent("5:Alpha");
    expect(setItemSpy).toHaveBeenCalledTimes(1);

    // Different ID without name falls back to "Project #<id>"
    fireEvent.click(screen.getByRole("button", { name: "Set New Id No Name" }));
    expect(screen.getByTestId("active-project")).toHaveTextContent("7:Project #7");
    expect(JSON.parse(window.localStorage.getItem(ACTIVE_PROJECT_STORAGE_KEY))).toEqual({
      id: 7,
      name: "Project #7"
    });

    // Setting null clears activeProject
    fireEvent.click(screen.getByRole("button", { name: "Set Null" }));
    expect(screen.getByTestId("active-project")).toHaveTextContent("none");
    expect(window.localStorage.getItem(ACTIVE_PROJECT_STORAGE_KEY)).toBeNull();
  });

  test("syncs activeProject across tabs via window storage events and clear custom event", () => {
    render(
      <ActiveProjectProvider>
        <ProviderConsumer />
      </ActiveProjectProvider>
    );

    expect(screen.getByTestId("active-project")).toHaveTextContent("none");

    // Cross-tab set
    act(() => {
      window.dispatchEvent(
        new StorageEvent("storage", {
          key: ACTIVE_PROJECT_STORAGE_KEY,
          newValue: JSON.stringify({ id: 42, name: "Cross-Tab Workspace" })
        })
      );
    });
    expect(screen.getByTestId("active-project")).toHaveTextContent("42:Cross-Tab Workspace");

    // Unrelated storage key should be ignored
    act(() => {
      window.dispatchEvent(
        new StorageEvent("storage", {
          key: "unrelated_key",
          newValue: null
        })
      );
    });
    expect(screen.getByTestId("active-project")).toHaveTextContent("42:Cross-Tab Workspace");

    // Invalid JSON clears cleanly
    act(() => {
      window.dispatchEvent(
        new StorageEvent("storage", {
          key: ACTIVE_PROJECT_STORAGE_KEY,
          newValue: "{broken-json"
        })
      );
    });
    expect(screen.getByTestId("active-project")).toHaveTextContent("none");

    // Restore valid then clear via null storage event
    act(() => {
      window.dispatchEvent(
        new StorageEvent("storage", {
          key: ACTIVE_PROJECT_STORAGE_KEY,
          newValue: JSON.stringify({ id: 12, name: "Restored" })
        })
      );
    });
    expect(screen.getByTestId("active-project")).toHaveTextContent("12:Restored");

    act(() => {
      window.dispatchEvent(
        new StorageEvent("storage", {
          key: ACTIVE_PROJECT_STORAGE_KEY,
          newValue: null
        })
      );
    });
    expect(screen.getByTestId("active-project")).toHaveTextContent("none");

    // Custom clear event
    fireEvent.click(screen.getByRole("button", { name: "Set Alpha" }));
    expect(screen.getByTestId("active-project")).toHaveTextContent("5:Alpha");

    act(() => {
      window.dispatchEvent(new Event(ACTIVE_PROJECT_CLEAR_EVENT));
    });
    expect(screen.getByTestId("active-project")).toHaveTextContent("none");
  });

  test("retains current_user_role in memory across same-project updates without persisting role to localStorage", () => {
    function RoleConsumer() {
      const { activeProject, setActiveProject } = useActiveProject();
      return (
        <div>
          <span data-testid="role-value">{activeProject?.current_user_role ?? "none"}</span>
          <button
            type="button"
            onClick={() => setActiveProject({ id: 5, name: "Alpha", current_user_role: "viewer" })}
          >
            Set With Role
          </button>
          <button type="button" onClick={() => setActiveProject({ id: 5, name: "Alpha" })}>
            Update Same Project Without Role
          </button>
          <button type="button" onClick={() => setActiveProject({ id: 6, name: "Beta" })}>
            Switch Project Without Role
          </button>
        </div>
      );
    }

    render(
      <ActiveProjectProvider>
        <RoleConsumer />
      </ActiveProjectProvider>
    );

    fireEvent.click(screen.getByRole("button", { name: /set with role/i }));
    expect(screen.getByTestId("role-value")).toHaveTextContent("viewer");
    expect(JSON.parse(window.localStorage.getItem(ACTIVE_PROJECT_STORAGE_KEY))).toEqual({
      id: 5,
      name: "Alpha"
    });

    // Updating the same project without current_user_role preserves the in-memory role
    fireEvent.click(screen.getByRole("button", { name: /update same project without role/i }));
    expect(screen.getByTestId("role-value")).toHaveTextContent("viewer");

    // Switching to another project clears the previous project's role
    fireEvent.click(screen.getByRole("button", { name: /switch project without role/i }));
    expect(screen.getByTestId("role-value")).toHaveTextContent("none");
  });
});
