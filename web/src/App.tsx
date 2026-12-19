import { Suspense, useEffect, useRef, useState } from "react";
import { NavLink, Route, Routes, useLocation } from "react-router-dom";
import { useApi, useConnected, useLive } from "./api";
import { LookButton } from "./components/ThemePicker";
import HealthBanner from "./components/HealthBanner";
import DarkBanner from "./components/DarkBanner";
import SosAlarm from "./components/SosAlarm";
import NavIcon from "./components/NavIcon";
import SetupWizard, { setupDone } from "./components/SetupWizard";
import Login from "./pages/Login";
// Survey mode must open with no signal, and the offline copy only keeps files already loaded,
// so Survey stays in the main bundle. Every other page loads when it is first opened.
import Survey from "./pages/Survey";
import { batteryPercent } from "./battery";
import { signOut, useMe } from "./auth";
import { lazyPage } from "./lazyPage";
import { moveGroup, workspaceOrder } from "./workspace";
const LiveMap = lazyPage(() => import("./pages/LiveMap"));
const Packets = lazyPage(() => import("./pages/Packets"));
const Nodes = lazyPage(() => import("./pages/Nodes"));
const Channels = lazyPage(() => import("./pages/Channels"));
const Messages = lazyPage(() => import("./pages/Messages"));
const Fleet = lazyPage(() => import("./pages/Fleet"));
const Linked = lazyPage(() => import("./pages/Linked"));
const Observers = lazyPage(() => import("./pages/Observers"));
const Coverage = lazyPage(() => import("./pages/Coverage"));
const Analytics = lazyPage(() => import("./pages/Analytics"));
const Alerts = lazyPage(() => import("./pages/Alerts"));
const Station = lazyPage(() => import("./pages/Station"));
const Settings = lazyPage(() => import("./pages/Settings"));
const Field = lazyPage(() => import("./pages/Field"));
const PublicMap = lazyPage(() => import("./pages/PublicMap"));
const Reach = lazyPage(() => import("./pages/Reach"));
const Doctor = lazyPage(() => import("./pages/Doctor"));
const Links = lazyPage(() => import("./pages/Links"));
const Kiosk = lazyPage(() => import("./pages/Kiosk"));

const NAV: [string, [string, string][]][] = [
  ["Live", [["/", "Live map"], ["/packets", "Packets"], ["/nodes", "Nodes"], ["/channels", "Channels"], ["/messages", "Messages"]]],
  ["Network", [["/doctor", "Mesh Doctor"], ["/links", "Link map"], ["/observers", "Observers"], ["/coverage", "Coverage"], ["/analytics", "Analytics"], ["/reach", "Reach"], ["/field", "Field work"]]],
  ["Fleet", [["/fleet", "My fleet"], ["/linked", "Linked stations"], ["/alerts", "Alerts"]]],
  ["System", [["/station", "Station"], ["/kiosk", "Kiosk screen"], ["/settings", "Settings"]]],
];

export default function App() {
  const loc = useLocation();
  const me = useMe();
  if (loc.pathname === "/public") return <Suspense fallback={<PageLoading />}><PublicMap /></Suspense>;
  // Survey mode must open with no signal, when the station can't say who is signed in.
  if (loc.pathname === "/survey") return me?.accounts_on && !me.user ? <Login publicMap={false} /> : <Survey />;
  if (!me) return <div className="empty" style={{ padding: 24 }}>Loading…</div>;
  if (me.accounts_on && !me.user) return <Login publicMap={me.public_map} />;
  // The SOS alarm sits above every signed-in page, the kiosk screen included.
  if (loc.pathname === "/kiosk") return <><SosAlarm /><Suspense fallback={<PageLoading />}><Kiosk /></Suspense></>;
  return <><SosAlarm /><Dashboard /></>;
}

const GROUPS = NAV.map(([group]) => group);
const WORKSPACE_KEY = "notoryx.ops.workspace-order.v1";

function Dashboard() {
  const [order, setOrder] = useState(() => {
    try { return workspaceOrder(GROUPS, JSON.parse(localStorage.getItem(WORKSPACE_KEY) || "null")); }
    catch { return [...GROUPS]; }
  });
  useEffect(() => {
    try { localStorage.setItem(WORKSPACE_KEY, JSON.stringify(order)); } catch { /* storage may be unavailable */ }
  }, [order]);
  const orderedNav = order.map((group) => NAV.find(([name]) => name === group)!).filter(Boolean);
  const me = useMe();
  const live = useConnected();
  const { data: open } = useApi<any[]>("/api/alerts?open=true", 30000);
  const unread = useUnreadDms();
  const { data: info } = useApi<any>("/api/station", 15000);
  const { data: addons } = useApi<any[]>("/api/addons");
  const { data: health } = useApi<any>("/api/station/radio", 120000);
  const battery = batteryPercent(health?.battery_mv);
  const { data: upd } = useApi<any>(me?.is_admin ? "/api/updates" : null, 6 * 3600 * 1000);
  const update = upd?.newer ? upd.latest?.version : null;
  const addonUpdates = ((upd?.addons || []) as any[]).filter((a) => a.newer).length;
  const updateText = update ? `Version ${update} is ready` : addonUpdates ? `${addonUpdates} add-on update${addonUpdates > 1 ? "s" : ""}` : null;
  const [wizard, setWizard] = useState(false);
  const asked = useRef(false);
  // A brand-new station (no radio, no feeds) opens the setup guide once. Station › Setup guide opens it again.
  useEffect(() => {
    if (asked.current || !info || !me) return;
    asked.current = true;
    if (me.is_admin && !setupDone() && !info.demo && info.radio?.transport === "none" && (info.mqtt || []).length === 0) setWizard(true);
  }, [info, me]);
  useEffect(() => {
    const open = () => setWizard(true);
    window.addEventListener("notoryx-setup", open);
    return () => window.removeEventListener("notoryx-setup", open);
  }, []);
  const loc = useLocation();
  const full = loc.pathname === "/" || loc.pathname === "/coverage" || loc.pathname === "/links";
  return (
    <div className="shell">
      <nav className="side" aria-label="Pages">
        <div className="brand">
          <img src="/icon.svg" alt="" />
          <span>NOTORYX Ops</span>
        </div>
        {orderedNav.map(([group, items]) => (
          <div key={group} className="navgroup" role="group" aria-labelledby={`nav-${group}`}>
            <div className="navhead" id={`nav-${group}`}>{group}</div>
            {items.map(([to, label]) => (
              <NavLink key={to} to={to} end={to === "/"}>
                <NavIcon to={to} />
                {label}
                {to === "/alerts" && open && open.length > 0 && <span className="count pill warn">{open.length}</span>}
                {to === "/messages" && unread > 0 && <span className="count pill warn" aria-label={`${unread} unread`}>{unread}</span>}
                {to === "/settings" && updateText && <span className="count update-dot" role="img" aria-label="Update available" />}
              </NavLink>
            ))}
          </div>
        ))}
        {(addons || []).some((a) => a.page) && (
          <div className="navgroup" role="group" aria-labelledby="nav-addons">
            <div className="navhead" id="nav-addons">Add-ons</div>
            {(addons || []).filter((a) => a.page).map((a) => (
              <a key={a.id} href={a.page} title={`Add-on, ${a.license}`}>
                {a.name}
              </a>
            ))}
          </div>
        )}
        <div className="foot">
          {updateText && (
            <NavLink to="/settings#set-updates" className="update-badge" title="Open Settings to install it">
              <svg viewBox="0 0 16 16" width="16" height="16" aria-hidden="true">
                <circle cx="8" cy="8" r="7" fill="none" stroke="currentColor" strokeWidth="1.5" />
                <path d="M8 11.5v-6M5.2 7.8 8 5l2.8 2.8" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" />
              </svg>
              <span>
                <strong>Update available</strong>
                <small>{updateText}</small>
              </span>
            </NavLink>
          )}
          <details style={{ marginBottom: 8 }}>
            <summary>Customize workspace</summary>
            <div className="small muted">Reorder page groups on this device.</div>
            {order.map((group, index) => (
              <div className="row" key={group}>
                <span style={{ flex: 1 }}>{group}</span>
                <button className="small" aria-label={`Move ${group} up`} disabled={index === 0}
                  onClick={() => setOrder((old) => moveGroup(old, group, -1))}>↑</button>
                <button className="small" aria-label={`Move ${group} down`} disabled={index === order.length - 1}
                  onClick={() => setOrder((old) => moveGroup(old, group, 1))}>↓</button>
              </div>
            ))}
            <button className="small" onClick={() => setOrder([...GROUPS])}>Reset workspace</button>
          </details>
          <LookButton />
          <div style={{ marginTop: 8 }}>{info?.name || "Station"}</div>
          <div>
            <span className={live ? "dot live" : "dot"} style={{ background: live ? "var(--ok)" : "var(--bad)" }} />
            {live ? "Live" : "Reconnecting"}
            {info?.demo ? " · demo data" : ""}
          </div>
          {battery != null && (
            <div title="Station radio battery, worked out from its voltage. A guide only; reads high while charging."
              style={{ color: battery < 20 ? "var(--bad)" : undefined }}>
              Radio battery {battery}%
            </div>
          )}
          <div>
            v{info?.version || ""}
          </div>
          {me?.user && (
            <div className="row" style={{ marginTop: 6 }}>
              <span className="ell" title={me.user.role}>{me.user.username}</span>
              {me.accounts_on && <button className="small" onClick={() => signOut()}>Sign out</button>}
            </div>
          )}
        </div>
      </nav>
      <main className={full ? "main full" : "main"}>
        <DarkBanner />
        <HealthBanner />
        <Suspense fallback={<PageLoading />}>
        <Routes>
          <Route path="/" element={<LiveMap />} />
          <Route path="/packets" element={<Packets />} />
          <Route path="/nodes" element={<Nodes />} />
          <Route path="/channels" element={<Channels />} />
          <Route path="/messages" element={<Messages />} />
          <Route path="/fleet" element={<Fleet />} />
          <Route path="/linked" element={<Linked />} />
          <Route path="/observers" element={<Observers />} />
          <Route path="/coverage" element={<Coverage />} />
          <Route path="/field" element={<Field />} />
          <Route path="/reach" element={<Reach />} />
          <Route path="/doctor" element={<Doctor />} />
          <Route path="/links" element={<Links />} />
          <Route path="/analytics" element={<Analytics />} />
          <Route path="/alerts" element={<Alerts />} />
          <Route path="/station" element={<Station />} />
          <Route path="/settings" element={<Settings />} />
          <Route path="*" element={<div className="empty">That page doesn't exist.</div>} />
        </Routes>
        </Suspense>
      </main>
      {wizard && <SetupWizard onClose={() => setWizard(false)} />}
    </div>
  );
}

/** Unread direct messages, kept current by live events. */
function useUnreadDms(): number {
  const { data } = useApi<any>("/api/dms", 60000);
  const [n, setN] = useState(0);
  useEffect(() => {
    setN(data?.unread || 0);
  }, [data]);
  useLive((ev) => {
    if ((ev.type === "dm" || ev.type === "dm_read") && typeof ev.unread === "number") setN(ev.unread as number);
  });
  return n;
}

/** Shown for the moment a page's code is loading. Kept quiet so fast loads don't flash. */
function PageLoading() {
  return <div className="empty page-loading" role="status" aria-live="polite">Loading…</div>;
}
