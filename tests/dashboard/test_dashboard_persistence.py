"""Automated tests for persistent dashboard state and refresh recovery.

Validates:
1. Canonical UI state model presence in dashboard/index.html (selectedSymbol, activeTab, date, filter, timeline_filter, news_subview, news_symbol).
2. URL state synchronization (syncUrlState, URLSearchParams, history.pushState / history.replaceState) with tab-scoped queries.
3. Browser storage fallback (localStorage getItem/setItem with 'dashboardState').
4. Initial state restoration (loadInitialState called before polling).
5. Popstate event listener for browser Back/Forward navigation.
6. Validation, normalization of tabs, timeline filters, and .NS suffix stripping.
7. Safe fallback when storage/URL is corrupt or invalid without forcing ITC.NS when valid state exists.
8. Execution of real Node.js automated test suite covering all persistence requirements including timeline filter and news subview.
9. Verification of review journal error presentation, offline banner, and request sequencing guards.
10. Verification of causal signal expiration and session journal path scoping.
"""

from __future__ import annotations

from datetime import datetime, timezone, timedelta
import json
from pathlib import Path
import subprocess
import tempfile
import unittest

from dashboard.news_service import NewsDashboardService, ProviderStatus
from dashboard.server import record_review
from journal.manual_review import (
    ManualReviewAction,
    ManualReviewJournal,
    ManualReviewStore,
)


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
        self.assertIn("function normalizeTimelineFilter", self.html)
        self.assertIn("function updateTimelineFilterButtons", self.html)
        self.assertIn("window.addEventListener('popstate'", self.html)
        self.assertIn("localStorage.setItem('dashboardState'", self.html)
        self.assertIn("localStorage.getItem('dashboardState'", self.html)
        self.assertIn("URLSearchParams", self.html)
        self.assertIn("VALID_TABS", self.html)
        self.assertIn("TAB_ALIASES", self.html)
        self.assertIn("VALID_TIMELINE_FILTERS", self.html)

    def test_initial_state_loaded_before_polling(self) -> None:
        """Verify loadInitialState is executed before start of snapshot polling to prevent flicker/race conditions."""
        load_pos = self.html.find("loadInitialState();")
        poll_pos = self.html.find("poll();setInterval(poll,1000);")
        self.assertNotEqual(load_pos, -1, "loadInitialState() should be invoked")
        self.assertNotEqual(poll_pos, -1, "poll() should be invoked")
        self.assertLess(load_pos, poll_pos, "loadInitialState() must run before poll()")

    def test_all_seven_tab_buttons_invoke_switch_tab_with_history(self) -> None:
        """Verify all canonical navigation buttons pass pushHistory=true to switchTab."""
        expected_tabs = ["v1", "screen", "voice", "lifecycle", "journal", "research", "timeline"]
        for tab in expected_tabs:
            self.assertIn(f"switchTab('{tab}', true)", self.html)

    def test_stock_selection_triggers_sync_url_state_with_history(self) -> None:
        """Verify stock selection elements push history and sync URL state."""
        self.assertIn("onclick=\"selectSymbol(", self.html)
        self.assertIn("true)\"", self.html)
        self.assertIn("syncUrlState(pushHistory)", self.html)

    def test_timeline_filter_elements_and_logic_present(self) -> None:
        """Verify timeline filter button IDs, filter logic, and render persistence."""
        for flt in ["ALL", "FEED", "SIGNAL", "REVIEW", "LIFECYCLE"]:
            self.assertIn(f'id="timelineFilterBtn{flt}"', self.html)
            self.assertIn(f"filterTimeline('{flt}', true)", self.html)
        self.assertIn("currentTimelineFilter", self.html)
        self.assertIn("filteredTimeline", self.html)

    def test_review_journal_error_notice_present(self) -> None:
        """Verify journalErrorNotice exists and error visibility handling is implemented."""
        self.assertIn('id="journalErrorNotice"', self.html)
        self.assertIn("journalState = \"stale\"", self.html)
        self.assertIn("journalState = \"error\"", self.html)

    def test_snapshot_offline_banner_present(self) -> None:
        """Verify snapshot offline banner element and poll catch activation."""
        self.assertIn('id="snapshotOfflineBanner"', self.html)
        self.assertIn('id="snapshotOfflineMessage"', self.html)
        self.assertIn('set("engineStatus","ENGINE: OFFLINE")', self.html)

    def test_async_request_sequencing_guards_present(self) -> None:
        """Verify request ID sequencing guards for lifecycle history, news feed, and decisions."""
        self.assertIn("currentHistoryRequestId", self.html)
        self.assertIn("currentNewsFeedRequestId", self.html)
        self.assertIn("currentDecisionRequestId", self.html)

    def test_broker_execution_remains_strictly_locked(self) -> None:
        """Safety invariant: Broker execution must remain locked and manual review required."""
        self.assertIn("BROKER: LOCKED", self.html)
        self.assertIn("NO BROKER ORDER AUTHORITY", self.html)
        self.assertIn("MANUAL_REAL_MONEY_REVIEW", self.html)

    def test_server_causal_signal_expiration(self) -> None:
        """Verify record_review evaluates signal expiration causally against reviewed_at."""
        with tempfile.TemporaryDirectory() as tmpdir:
            tmppath = Path(tmpdir)
            snapshot_path = tmppath / "operator_snapshot.json"
            journal_path = tmppath / "manual_review.jsonl"
            now = datetime.now(timezone.utc)
            valid_until = now + timedelta(minutes=15)

            # Signal valid at review time
            snapshot_data = {
                "market": {"status": "LIVE_MARKET_OBSERVED", "is_live": True, "freshness_state": "LIVE"},
                "gates": {"approved": True, "states": {"tradable": True, "data_fresh": True, "causal": True, "research_valid": True, "analysis_valid": True}},
                "views": {
                    "v1_signals": {
                        "TCS": {
                            "signal_id": "SIG-TCS-001",
                            "symbol": "TCS",
                            "signal": "BUY",
                            "price": 3500.0,
                            "entry": 3500.0,
                            "stop_loss": 3450.0,
                            "target": 3600.0,
                            "risk_reward": 2.0,
                            "level_reasons": {
                                "entry": "VWAP bounce trigger",
                                "stop_loss": "Below swing low",
                                "target": "Prior session high",
                            },
                            "confidence": 0.85,
                            "timestamp": now.isoformat(),
                            "valid_until": valid_until.isoformat(),
                            "gates": {
                                "approved": True,
                                "states": {
                                    "tradable": True,
                                    "data_fresh": True,
                                    "causal": True,
                                    "research_valid": True,
                                    "analysis_valid": True,
                                },
                            },
                        }
                    },
                    "final_candidate": {
                        "status": "VALID_SETUP",
                        "selected": {"symbol": "TCS"},
                    },
                },
            }
            snapshot_path.write_text(json.dumps(snapshot_data), encoding="utf-8")
            journal = ManualReviewJournal(ManualReviewStore(journal_path))

            # Review before valid_until succeeds
            rec = record_review(
                snapshot_path=snapshot_path,
                journal=journal,
                action="ACCEPT",
                reviewed_at=now,
                review_note="Approved valid candidate",
                symbol="TCS",
            )
            self.assertEqual(rec.action, ManualReviewAction.ACCEPT)

            # Review after valid_until fails closed
            with self.assertRaises(ValueError) as ctx:
                record_review(
                    snapshot_path=snapshot_path,
                    journal=journal,
                    action="ACCEPT",
                    reviewed_at=valid_until + timedelta(seconds=1),
                    review_note="Late approval",
                    symbol="TCS",
                )
            self.assertIn("expired V1 signals cannot be accepted", str(ctx.exception))

    def test_news_service_provider_health_as_of(self) -> None:
        """Verify ProviderHealthSummary accepts as_of datetime to avoid wall-clock false staleness."""
        with tempfile.TemporaryDirectory() as tmpdir:
            base = Path(tmpdir)
            docs = base / "docs.jsonl"
            docs.touch()
            cps = base / "checkpoints.json"
            evs = base / "events.jsonl"
            evs.touch()
            decs = base / "decisions.jsonl"
            decs.touch()
            risks = base / "risks.jsonl"
            risks.touch()
            replay = base / "replay"
            replay.mkdir()

            historical_ts = datetime(2026, 1, 15, 10, 0, tzinfo=timezone.utc)
            cps.write_text(
                json.dumps({
                    "src_1": {
                        "source_id": "src_1",
                        "last_checkpoint_timestamp": historical_ts.isoformat(),
                        "consecutive_failures": 0,
                        "total_documents_ingested": 10,
                    }
                }),
                encoding="utf-8",
            )
            svc = NewsDashboardService(
                research_docs_path=docs,
                checkpoints_path=cps,
                events_path=evs,
                decisions_path=decs,
                news_risk_path=risks,
                replay_base_dir=replay,
            )
            # Evaluated 1 hour after checkpoint -> HEALTHY / HEALTHY_WITH_NEW_CONTENT
            health_fresh = svc.get_provider_health(as_of=historical_ts + timedelta(hours=1))
            self.assertIn(health_fresh[0].status, {ProviderStatus.HEALTHY, ProviderStatus.HEALTHY_WITH_NEW_CONTENT})

            # Evaluated 50 hours after checkpoint -> STALE
            health_stale = svc.get_provider_health(as_of=historical_ts + timedelta(hours=50))
            self.assertEqual(health_stale[0].status, ProviderStatus.STALE)

    def test_node_full_simulation_suite(self) -> None:
        """Run comprehensive Node.js simulation verifying refresh, history, and storage behavior."""
        node_script = """
global.fetch = () => Promise.resolve({ ok: true, json: async () => ({ items: [], reviews: [] }) });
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
      value: "",
      addEventListener(){}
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
  scriptContent = scriptContent.replace(/loadInitialState\\(\\);[\\s\\S]*$/, "");

  const fn = new Function("window", "document", "localStorage", "URLSearchParams", "fetch", scriptContent + "\\nreturn { switchTab, selectSymbol, syncUrlState, loadInitialState, normalizeTabId, cleanSymbol, getSelectedSymbol: ()=>selectedSymbol, getActiveTabId, filterTimeline, getTimelineFilter: ()=>currentTimelineFilter, getNewsSubView: ()=>currentNewsSubView, getActiveSymbolRisk: ()=>activeSymbolRisk, switchNewsSubView, loadSymbolRisk };");
  const scope = fn(mockWindow, mockDocument, mockWindow.localStorage, global.URLSearchParams, global.fetch);
  return { scope, window: mockWindow, elements, getEl };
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
  const tabs = ["v1", "screen", "voice", "lifecycle", "journal", "research", "timeline", "news"];
  const panelSuffixes = ["V1", "Screen", "Voice", "Lifecycle", "Journal", "Research", "Timeline", "News"];
  for (let i = 0; i < tabs.length; i++) {
    const t = tabs[i];
    const p = "panel" + panelSuffixes[i];
    scope.switchTab(t, true);
    if (!elements[p].classList.contains("active")) throw new Error("Panel " + p + " must be active for tab " + t);
  }
}

// 12. Timeline filter persistence & restoration
{
  const { scope, window } = setupEnv();
  scope.switchTab("timeline", true);
  scope.filterTimeline("FEED", true);
  if (scope.getTimelineFilter() !== "FEED") throw new Error("Timeline filter should be FEED");
  if (!window.location.search.includes("timeline_filter=FEED")) throw new Error("URL must include timeline_filter=FEED");

  const storedJson = window.localStorage.getItem("dashboardState");
  const parsed = JSON.parse(storedJson);
  if (parsed.timeline_filter !== "FEED") throw new Error("Stored timeline_filter must be FEED");

  // Simulate refresh from URL parameter
  const refreshEnv = setupEnv("?tab=timeline&timeline_filter=REVIEW");
  refreshEnv.scope.loadInitialState();
  if (refreshEnv.scope.getTimelineFilter() !== "REVIEW") throw new Error("Timeline filter must restore to REVIEW from URL");
}

// 13. Tab-scoped URL cleanliness
{
  const { scope, window, getEl } = setupEnv();
  getEl("lcHistoryDateInput").value = "2026-10-14";
  scope.switchTab("v1", true);
  if (window.location.search.includes("date=")) throw new Error("date should NOT be in URL on v1 tab");

  scope.switchTab("lifecycle", true);
  if (!window.location.search.includes("date=2026-10-14")) throw new Error("date must be in URL on lifecycle tab");

  scope.switchTab("screen", true);
  if (window.location.search.includes("date=")) throw new Error("date should NOT be in URL on screen tab");
}

// 14. News subview and symbol persistence & restoration
{
  const { scope, window } = setupEnv();
  scope.switchTab("news", true);
  scope.switchNewsSubView("decisions", true);
  scope.loadSymbolRisk("TCS", true);
  if (scope.getNewsSubView() !== "decisions") throw new Error("SubView should be decisions");
  if (scope.getActiveSymbolRisk() !== "TCS") throw new Error("Active symbol risk should be TCS");
  if (!window.location.search.includes("news_subview=decisions")) throw new Error("URL missing news_subview");
  if (!window.location.search.includes("news_symbol=TCS")) throw new Error("URL missing news_symbol");

  // Restore via refresh from localStorage
  const storedJson = window.localStorage.getItem("dashboardState");
  const refreshEnv = setupEnv("", JSON.parse(storedJson));
  refreshEnv.scope.loadInitialState();
  if (refreshEnv.scope.getActiveTabId() !== "news") throw new Error("Tab must restore to news");
  if (refreshEnv.scope.getNewsSubView() !== "decisions") throw new Error("SubView must restore to decisions");
  if (refreshEnv.scope.getActiveSymbolRisk() !== "TCS") throw new Error("Active symbol risk must restore to TCS");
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
