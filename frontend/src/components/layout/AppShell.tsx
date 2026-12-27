"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useSyncExternalStore, type ReactNode } from "react";
import { USE_MOCK_API } from "@/lib/config";
import { useAuth } from "../AuthProvider";
import { Logo, WaveIcon } from "./Logo";

const ICONS = {
  home: <path d="M4 11l8-7 8 7v9H4z" />,
  meetings: (
    <>
      <rect x="4" y="5" width="16" height="15" rx="3" />
      <path d="M4 10h16M9 3v4M15 3v4" />
    </>
  ),
  actions: <path d="M5 6l2 2 3-3M5 14l2 2 3-3M13 7h7M13 15h7" />,
  settings: <path d="M4 7h10M18 7h2M4 17h2M10 17h10M16 5v4M8 15v4" />,
};

const LINKS: { href: string; label: string; icon: keyof typeof ICONS }[] = [
  { href: "/", label: "Home", icon: "home" },
  { href: "/meetings", label: "Meetings", icon: "meetings" },
  { href: "/actions", label: "Actions", icon: "actions" },
  { href: "/settings", label: "Settings", icon: "settings" },
];

function isActive(pathname: string, href: string) {
  if (href === "/") return pathname === "/";
  if (href === "/meetings") return pathname === "/meetings" || /^\/meetings\/(?!new)/.test(pathname);
  return pathname.startsWith(href);
}

function initials(name: string) {
  return (
    name
      .split(/\s+/)
      .filter(Boolean)
      .slice(0, 2)
      .map((part) => part[0]?.toUpperCase())
      .join("") || "?"
  );
}

const COLLAPSED_KEY = "baraza.sidebar.collapsed";
const COLLAPSED_EVENT = "baraza:sidebar";

// Kept in the browser, so the choice survives a reload. The server always renders it open.
function subscribeCollapsed(onChange: () => void) {
  window.addEventListener(COLLAPSED_EVENT, onChange);
  return () => window.removeEventListener(COLLAPSED_EVENT, onChange);
}

function Sidebar() {
  const collapsed = useSyncExternalStore(
    subscribeCollapsed,
    () => window.localStorage.getItem(COLLAPSED_KEY) === "1",
    () => false,
  );
  function toggle() {
    window.localStorage.setItem(COLLAPSED_KEY, collapsed ? "0" : "1");
    window.dispatchEvent(new Event(COLLAPSED_EVENT));
  }
  const pathname = usePathname();
  const { user, signOut } = useAuth();
  return (
    <nav
      aria-label="Main"
      className={`flex flex-none items-center gap-1 overflow-x-auto border-b border-line bg-surface px-2.5 py-2 md:sticky md:top-0 md:h-screen md:flex-col md:items-stretch md:gap-0.5 md:overflow-visible md:border-b-0 md:bg-transparent md:px-3 md:py-6 ${collapsed ? "md:w-18" : "md:w-54"}`}
    >
      <Link href="/" aria-label="Baraza home" className={`flex-none px-3 md:pb-6 md:pt-1 ${collapsed ? "md:px-0 md:self-center" : ""}`}>
        <span className={collapsed ? "md:hidden" : ""}>
          <Logo />
        </span>
        {collapsed && (
          <span className="hidden h-[34px] w-[34px] items-center justify-center rounded-[11px] bg-gradient-to-br from-brand to-violet md:inline-flex">
            <WaveIcon />
          </span>
        )}
      </Link>
      {LINKS.map((link) => {
        const active = isActive(pathname, link.href);
        return (
          <Link
            key={link.href}
            href={link.href}
            aria-current={active ? "page" : undefined}
            title={collapsed ? link.label : undefined}
            className={`flex min-h-11 flex-none items-center gap-3 rounded-xl px-3 text-[15px] whitespace-nowrap ${
              active ? "bg-brand-soft font-semibold text-brand-ink" : "font-medium text-secondary hover:bg-surface"
            } ${link.href === "/settings" ? "md:mt-3" : ""}`}
          >
            <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.9" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
              {ICONS[link.icon]}
            </svg>
            <span className={collapsed ? "md:sr-only" : ""}>{link.label}</span>
          </Link>
        );
      })}
      <button
        type="button"
        onClick={toggle}
        aria-expanded={!collapsed}
        aria-label={collapsed ? "Expand the menu" : "Collapse the menu"}
        className="hidden min-h-11 items-center gap-3 rounded-xl px-3 text-sm font-medium text-muted hover:bg-surface md:mt-auto md:flex"
      >
        <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.9" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
          <path d={collapsed ? "M9 6l6 6-6 6" : "M15 6l-6 6 6 6"} />
        </svg>
        {!collapsed && "Collapse"}
      </button>
      {user && (
        <div className={`hidden items-center gap-2.5 px-3 py-2 md:flex ${collapsed ? "md:flex-col md:px-0" : ""}`}>
          <span className="inline-flex h-9 w-9 flex-none items-center justify-center rounded-full bg-brand-soft text-[13px] font-bold text-brand-ink">
            {initials(user.name)}
          </span>
          <span className="flex min-w-0 flex-col">
            <span className={`truncate text-sm font-semibold ${collapsed ? "md:sr-only" : ""}`} title={user.email}>
              {user.name}
            </span>
            <button type="button" onClick={() => void signOut()} className="text-left text-xs text-muted hover:text-foreground">
              Sign out
            </button>
          </span>
        </div>
      )}
      {user && (
        <button type="button" onClick={() => void signOut()} className="ml-auto flex-none px-3 text-sm font-medium whitespace-nowrap text-muted md:hidden">
          Sign out
        </button>
      )}
    </nav>
  );
}

/** The signed in frame: a sidebar and the page. The sign in page stands on its own. */
export function AppShell({ children }: { children: ReactNode }) {
  const pathname = usePathname();
  if (pathname === "/login") return <>{children}</>;
  return (
    <div className="flex min-h-screen flex-col md:flex-row">
      <Sidebar />
      <div className="flex min-w-0 flex-1 flex-col">
        {USE_MOCK_API && (
          <p role="status" className="bg-accent-soft px-4 py-2 text-center text-sm text-accent-ink">
            Browser simulation: fictional transcript and minutes. No bot joins Google Meet.
          </p>
        )}
        <main className="flex flex-1 flex-col">{children}</main>
      </div>
    </div>
  );
}
