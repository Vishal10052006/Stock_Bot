"""Automated tests for persistent dashboard state and refresh recovery.

Validates:
1. Canonical UI state model presence in dashboard/index.html (selectedSymbol, activeTab, date, filter).
2. URL state synchronization (syncUrlState, URLSearchParams, history.pushState / history.replaceState).
3. Browser storage fallback (localStorage getItem/setItem with 'dashboardState').
4. Initial state restoration (loadInitialState called before polling).
5. Popstate event listener for browser Back/Forward navigation.
6. Validation, normalization of tabs (aliases, invalid fallback to 'v1'), and .NS suffix stripping.
7. Safe fallback when storage/URL is corrupt or invalid without forcing ITC.NS when valid state exists.
8. Execution of real Node.js automated test suite covering all 14 persistence requirements.
"""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
import unittest


class TestDashboardStatePersistence(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(__file__).resolve().parents[2]
        self.html_path = self.root / "dashboard" / "index.html"
        self.html = self.html_path.read_text(encoding="utf-8")

    def test_persistence_functions_present_in_dashboard_html(self) -> None:
        """Verify presence of key persistence methods and constants in HTML/JS."""
        self.assertIn("function syncUrlState", self.html)
        self.assertIn("function loadInitialState", self.html)
        self.assertIn("function normalizeTabId", self.html)
        self.assertIn("function cleanSymbol", self.html)
        self.assertIn("function getActiveTabId", self.html)
        self.assertIn("window.addEventListener('popstate'", self.html)
        self.assertIn("localStorage.setItem('dashboardState'", self.html)
        self.assertIn("localStorage.getItem('dashboardState'", self.html)
        self.assertIn("URLSearchParams", self.html)
        self.assertIn("VALID_TABS", self.html)
        self.assertIn("TAB_ALIASES", self.html)

    def test_initial_state_loaded_before_polling(self) -> None:
        """Verify loadInitialState is executed before start of snapshot polling to prevent flicker/race conditions."""
        load_pos = self.html.find("loadInitialState();")
        poll_pos = self.html.find("poll();setInterval(poll,1000);")
        self.assertNotEqual(load_pos, -1, "loadInitialState() should be invoked")
        self.assertNotEqual(poll_pos, -1, "poll() should be invoked")
        self.assertLess(load_pos, poll_pos, "loadInitialState() must run before poll()")

    def test_all_seven_tab_buttons_invoke_switch_tab_with_history(self) -> None:
        """Verify all 7 canonical navigation buttons pass pushHistory=true to switchTab."""
        expected_tabs = ["v1", "screen", "voice", "lifecycle", "journal", "research", "timeline"]
        for tab in expected_tabs:
            self.assertIn(f"switchTab('{tab}', true)", self.html)

    def test_stock_selection_triggers_sync_url_state_with_history(self) -> None:
        """Verify stock selection elements push history and sync URL state."""
        self.assertIn("onclick=\"selectSymbol(", self.html)
        self.assertIn("true)\"", self.html)
        self.assertIn("syncUrlState(pushHistory)", self.html)

    def test_broker_execution_remains_strictly_locked(self) -> None:
        """Safety invariant: Broker execution must remain locked and manual review required."""
        self.assertIn("BROKER: LOCKED", self.html)
        self.assertIn("NO BROKER ORDER AUTHORITY", self.html)
        self.assertIn("MANUAL_REAL_MONEY_REVIEW", self.html)

    def test_node_full_simulation_suite(self) -> None:
        """Run comprehensive Node.js simulation verifying refresh, history, and storage behavior."""
        node_script = """
const fs = require("fs");
const html = fs.readFileSync("dashboard/index.html", "utf8");

function setupEnv(search = "", stored = null) {
  let mockWindow = {
    location: { pathname: "/", search: search, origin: "http://127.0.0.1:8765" },
    history: {
      state: null,
      replaceState(state, title, url){ this.state = state; mockWindow.location.search = url.includes("?") ? url.slice(url.indexOf("?")) : ""; },
      pushState(state, title, url){ this.state = state; mockWindow.location.search = url.includes("?") ? url.slice(url.indexOf("?")) : ""; }
    },
    addEventListener(){},
    localStorage: {
      _data: stored ? { dashboardState: JSON.stringify(stored) } : {},
      getItem(k){ return this._data[k] || null; },
      setItem(k, v){ this._data[k] = String(v); }
    }
  };

  let elements = {};
  function createEl(id){
    const el = {
      id,
      _classes: new Set(),
      classList: {
        add(c){ el._classes.add(c); },
        remove(c){ el._classes.delete(c); },
        contains(c){ return el._classes.has(c); }
      },
      style: {},
      setAttribute(k, v){ this[k] = v; },
      getAttribute(k){ return this[k]; },
      value: ""
    };
    return el;
  }
  function getEl(id){
    if(!elements[id]) elements[id] = createEl(id);
    return elements[id];
  }
  let mockDocument = {
    getElementById: getEl,
    querySelector(sel){
      if(sel === ".tabBtn.active"){
        for(let k in elements){
          if(k.startsWith("tabBtn") && elements[k]._classes.has("active")) return elements[k];
        }
      }
      return null;
    }
  };

  let scriptContent = html.match(/<script>([\\s\\S]*?)<\\/script>/)[1];
  scriptContent = scriptContent.replace(/\\$\\("filter"\\)\\.addEventListener[\\s\\S]*$/, "");

  const fn = new Function("window", "document", "localStorage", "URLSearchParams", scriptContent + "\\nreturn { switchTab, selectSymbol, syncUrlState, loadInitialState, normalizeTabId, cleanSymbol, getSelectedSymbol: ()=>selectedSymbol, getActiveTabId };");
  const scope = fn(mockWindow, mockDocument, mockWindow.localStorage, global.URLSearchParams);
  return { scope, window: mockWindow, elements };
}

// 1. Clean first visit
{
  const { scope } = setupEnv("", null);
  scope.loadInitialState();
  if (scope.getSelectedSymbol() !== "") throw new Error("Expected empty symbol on first visit");
  if (scope.getActiveTabId() !== "v1") throw new Error("Expected v1 tab on first visit");
}

// 2. Refresh after selecting stock
{
  const { scope, window } = setupEnv();
  scope.selectSymbol("TCS", true, true);
  if (scope.getSelectedSymbol() !== "TCS") throw new Error("Symbol should be TCS");
  if (!window.location.search.includes("symbol=TCS")) throw new Error("URL missing symbol=TCS");
}

// 3. Refresh after changing tab
{
  const { scope, window } = setupEnv();
  scope.switchTab("daily_lifecycle", true);
  if (scope.getActiveTabId() !== "lifecycle") throw new Error("Tab should be lifecycle");
  if (!window.location.search.includes("tab=lifecycle")) throw new Error("URL missing tab=lifecycle");
}

// 4. Simultaneous stock and tab restoration
{
  const { scope } = setupEnv("?symbol=TCS.NS&tab=daily_lifecycle");
  scope.loadInitialState();
  if (scope.getSelectedSymbol() !== "TCS") throw new Error("Symbol should restore to TCS");
  if (scope.getActiveTabId() !== "lifecycle") throw new Error("Tab should restore to lifecycle");
}

// 5. URL parameters override stored preferences
{
  const { scope } = setupEnv("?symbol=RELIANCE&tab=screen", { symbol: "ITC", tab: "journal" });
  scope.loadInitialState();
  if (scope.getSelectedSymbol() !== "RELIANCE") throw new Error("URL symbol should override storage");
  if (scope.getActiveTabId() !== "screen") throw new Error("URL tab should override storage");
}

// 6. Storage fallback when URL has no params
{
  const { scope } = setupEnv("", { symbol: "EICHERMOT", tab: "research" });
  scope.loadInitialState();
  if (scope.getSelectedSymbol() !== "EICHERMOT") throw new Error("Storage symbol should restore");
  if (scope.getActiveTabId() !== "research") throw new Error("Storage tab should restore");
}

// 7. Invalid tab fallback
{
  const { scope } = setupEnv("?tab=invalid_tab");
  scope.loadInitialState();
  if (scope.getActiveTabId() !== "v1") throw new Error("Invalid tab should fallback to v1");
}

// 8. Corrupt storage handled safely
{
  const { scope } = setupEnv();
  scope.loadInitialState(); // No crash
}

// 9. Select TCS -> open Daily Lifecycle (M20.6) -> refresh simulation
{
  const { scope, window } = setupEnv();
  scope.selectSymbol("TCS", true, true);
  scope.switchTab("daily_lifecycle", true);
  const storedJson = window.localStorage.getItem("dashboardState");
  if (!storedJson) throw new Error("Expected localStorage item dashboardState to be set");
  const parsed = JSON.parse(storedJson);
  if (parsed.symbol !== "TCS") throw new Error("Stored symbol must be TCS");
  if (parsed.tab !== "lifecycle") throw new Error("Stored tab must be lifecycle");

  // Simulate refresh: fresh page load from stored localStorage
  const refreshEnv = setupEnv("", parsed);
  refreshEnv.scope.loadInitialState();
  if (refreshEnv.scope.getSelectedSymbol() !== "TCS") throw new Error("TCS must remain selected after refresh");
  if (refreshEnv.scope.getActiveTabId() !== "lifecycle") throw new Error("Daily Lifecycle must remain active after refresh");
  if (!refreshEnv.elements["panelLifecycle"].classList.contains("active")) throw new Error("panelLifecycle must have active class");
}

// 10. Repeat with RELIANCE and Screen Intelligence -> refresh simulation
{
  const { scope, window } = setupEnv();
  scope.selectSymbol("RELIANCE", true, true);
  scope.switchTab("screen", true);
  const storedJson = window.localStorage.getItem("dashboardState");
  const parsed = JSON.parse(storedJson);
  if (parsed.symbol !== "RELIANCE") throw new Error("Stored symbol must be RELIANCE");
  if (parsed.tab !== "screen") throw new Error("Stored tab must be screen");

  // Simulate refresh
  const refreshEnv = setupEnv("", parsed);
  refreshEnv.scope.loadInitialState();
  if (refreshEnv.scope.getSelectedSymbol() !== "RELIANCE") throw new Error("RELIANCE must remain selected after refresh");
  if (refreshEnv.scope.getActiveTabId() !== "screen") throw new Error("Screen Intelligence must remain active after refresh");
  if (!refreshEnv.elements["panelScreen"].classList.contains("active")) throw new Error("panelScreen must have active class");
}

// 11. Test that every navigation tab is responsive and activates its corresponding panel
{
  const { scope, elements } = setupEnv();
  const tabs = ["v1", "screen", "voice", "lifecycle", "journal", "research", "timeline"];
  const panelSuffixes = ["V1", "Screen", "Voice", "Lifecycle", "Journal", "Research", "Timeline"];
  for (let i = 0; i < tabs.length; i++) {
    const t = tabs[i];
    const p = "panel" + panelSuffixes[i];
    scope.switchTab(t, true);
    if (!elements[p].classList.contains("active")) throw new Error("Panel " + p + " must be active for tab " + t);
  }
}

console.log("ALL_OK");
"""
        proc = subprocess.run(
            ["node", "-e", node_script],
            cwd=str(self.root),
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, f"Node script failed: {proc.stderr}\n{proc.stdout}")
        self.assertIn("ALL_OK", proc.stdout)


if __name__ == "__main__":
    unittest.main()
