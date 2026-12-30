import { useFetcher, useLoaderData } from "react-router";
import { authenticate } from "../shopify.server";
import { useEffect, useState } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  ExternalLink,
  Languages,
  Mail,
  Settings as SettingsIcon,
} from "lucide-react";

import { backendFetch } from "../utils/backend.server";

const LANGUAGES = [
  "English",
  "German",
  "French",
  "Spanish",
  "Japanese",
];

const DEFAULT_SETTINGS = {
  notifications_enabled: true,
  notification_email: null,
  language: "English",
  auto_audit_enabled: false,
  auto_audit_frequency: "monthly",
  auto_reaudit_enabled: false,
  next_auto_audit_at: null,
  last_auto_audit_at: null,
};

const EMAIL_RE = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

// ── Server ──

export const loader = async ({ request }) => {
  const { admin, session } = await authenticate.admin(request);

  if (!session?.shop) {
    throw new Response("Shopify session is missing.", { status: 401 });
  }

  let shop;
  try {
    const response = await admin.graphql(`
      query SettingsStoreDetails {
        shop {
          name
          email
          myshopifyDomain
          plan { publicDisplayName }
        }
      }
    `);
    const result = await response.json();

    if (result.errors?.length || !result.data?.shop) {
      console.error("Settings store query failed:", result.errors);
      throw new Response("Unable to fetch Shopify store details.", { status: 502 });
    }
    shop = result.data.shop;
  } catch (error) {
    console.error("Settings loader error:", error);
    if (error instanceof Response) throw error;
    throw new Response("Unable to load Shopify store details.", { status: 500 });
  }

  const shopDomain = shop.myshopifyDomain || session.shop;

  // Saved settings come from the backend (source of truth)
  let settings = DEFAULT_SETTINGS;
  let settingsError = false;
  try {
    const res = await backendFetch(`/settings?shop_domain=${encodeURIComponent(shopDomain)}`);
    if (!res.ok) throw new Error(`Backend ${res.status}`);
    settings = { ...DEFAULT_SETTINGS, ...(await res.json()) };
  } catch (error) {
    console.error("Could not load settings from backend:", error);
    settingsError = true;
  }

  return {
    shopName: shop.name,
    shopEmail: shop.email || "",
    shopDomain,
    shopPlan: shop.plan?.publicDisplayName || "Unavailable",
    isConnected: true,
    settings,
    settingsError,
  };
};

export const action = async ({ request }) => {
  const { session } = await authenticate.admin(request);

  if (!session?.shop || !session?.accessToken) {
    return { ok: false, error: "Shopify session is missing." };
  }

  const form = await request.formData();

  const notificationsEnabled = form.get("notificationsEnabled") === "true";
  const notificationEmail = String(form.get("notificationEmail") || "").trim();
  const language = String(form.get("language") || "English");
  const autoAuditEnabled = form.get("autoAuditEnabled") === "true";
  const autoAuditFrequency = String(
    form.get("autoAuditFrequency") || "monthly"
  );
  const autoReauditEnabled = form.get("autoReauditEnabled") === "true";

  if (notificationsEnabled && !EMAIL_RE.test(notificationEmail)) {
    return { ok: false, error: "Please enter a valid notification email." };
  }
  if (!LANGUAGES.includes(language)) {
    return { ok: false, error: "Unsupported language." };
  }

  try {
    const res = await backendFetch("/settings", {
      method: "PUT",
      body: JSON.stringify({
        shop_domain: session.shop,
        access_token: session.accessToken,
        notifications_enabled: notificationsEnabled,
        notification_email: notificationsEnabled ? notificationEmail : null,
        language,
        auto_audit_enabled: autoAuditEnabled,
        auto_audit_frequency: autoAuditFrequency,
        auto_reaudit_enabled: autoReauditEnabled,
      }),
    });

    if (!res.ok) {
      let detail = `Backend error ${res.status}`;
      try {
        const body = await res.json();
        if (typeof body?.detail === "string") detail = body.detail;
      } catch {
        /* ignore */
      }
      return { ok: false, error: detail };
    }

    return { ok: true, settings: await res.json() };
  } catch (error) {
    return { ok: false, error: `Could not reach backend: ${error.message}` };
  }
};

// ── Page ──

export default function Settings() {
  const loaderData = useLoaderData();
  const fetcher = useFetcher();

  const {
    shopName,
    shopDomain,
    shopPlan,
    isConnected,
    shopEmail,
    settings: savedSettings,
    settingsError,
  } = loaderData;

  const [notificationsEnabled, setNotificationsEnabled] = useState(
    savedSettings.notifications_enabled
  );
  const [notificationEmail, setNotificationEmail] = useState(
    savedSettings.notification_email || shopEmail
  );
  const [language, setLanguage] = useState(savedSettings.language);
  const [autoAuditEnabled, setAutoAuditEnabled] = useState(
    savedSettings.auto_audit_enabled
  );
  const [autoReauditEnabled, setAutoReauditEnabled] = useState(
    savedSettings.auto_reaudit_enabled
  );
  const [autoAuditFrequency, setAutoAuditFrequency] = useState(
    savedSettings.auto_audit_frequency || "monthly"
  );

  const availableFrequencies =
    savedSettings.available_auto_audit_frequencies || ["monthly"];

  const frequencyLabels = {
    monthly: "Monthly",
    weekly: "Weekly",
    daily: "Daily",
  };

  const [showSaved, setShowSaved] = useState(false);
  const [localError, setLocalError] = useState("");

  const isSaving = fetcher.state !== "idle";
  const serverError = fetcher.data && !fetcher.data.ok ? fetcher.data.error : "";
  const nextRun =
    fetcher.data?.ok && fetcher.data.settings
      ? fetcher.data.settings.next_auto_audit_at
      : savedSettings.next_auto_audit_at;

  useEffect(() => {
    if (fetcher.data?.ok) {
      setShowSaved(true);
      const timer = window.setTimeout(() => setShowSaved(false), 2500);
      return () => window.clearTimeout(timer);
    }
  }, [fetcher.data]);

  const markDirty = () => {
    setShowSaved(false);
    setLocalError("");
  };

  const handleNotificationsToggle = (value) => {
    markDirty();
    setNotificationsEnabled(value);
    if (value && !notificationEmail.trim()) {
      setNotificationEmail(shopEmail);
    }
  };

  const handleSave = () => {
    const email = notificationEmail.trim();

    if (notificationsEnabled && !EMAIL_RE.test(email)) {
      setLocalError("Please enter a valid notification email.");
      return;
    }

    setLocalError("");
    fetcher.submit(
      {
        notificationsEnabled: String(notificationsEnabled),
        notificationEmail: email,
        language,
        autoAuditEnabled: String(autoAuditEnabled),
        autoAuditFrequency,
        autoReauditEnabled: String(autoReauditEnabled),
      },
      { method: "post" }
    );
  };

  const storeLabel = shopName || shopDomain || "Shopify store";
  const nextRunLabel = nextRun
    ? new Date(nextRun).toLocaleDateString(undefined, {
        year: "numeric",
        month: "short",
        day: "numeric",
      })
    : null;

  return (
    <main className="min-h-screen bg-[var(--app-bg)] px-5 py-8 sm:px-8">
      <div className="mx-auto max-w-5xl">
        <div className="mb-8">
          <div className="mb-2 flex items-center gap-2">
            <SettingsIcon size={22} className="text-[var(--app-text)]" />
            <h1 className="text-2xl font-bold text-[var(--app-text)]">Settings</h1>
          </div>
          <p className="text-sm text-[var(--app-muted)]">
            Configure store access, report delivery, automatic audits and re-audits.
          </p>
        </div>

        {settingsError && (
          <div
            role="alert"
            className="mb-6 flex items-start gap-2 rounded-lg border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-800"
          >
            <AlertTriangle size={16} className="mt-0.5 shrink-0" />
            Could not load your saved settings. Saving is disabled so existing settings
            aren&apos;t overwritten — please refresh the page.
          </div>
        )}

        {/* Store */}
        <SettingsSection title="Store">
          <SettingRow title="Store Name" description="Currently connected Shopify store">
            <div className="max-w-full rounded-md border border-[var(--app-border)] bg-[var(--acr-panel)] px-4 py-2 text-sm font-semibold text-[var(--app-text)]">
              {storeLabel}
            </div>
          </SettingRow>

          <SettingRow title="Store Domain" description="Primary Shopify store identifier">
            {shopDomain ? (
              <a
                href={`https://${shopDomain}`}
                target="_blank"
                rel="noreferrer"
                className="inline-flex items-center gap-2 rounded-md border border-[var(--app-border)] bg-[var(--acr-panel)] px-4 py-2 text-sm font-semibold text-[var(--app-text)] hover:bg-[var(--acr-cream)]"
              >
                {shopDomain}
                <ExternalLink size={14} />
              </a>
            ) : (
              <StatusBadge status="Not available" />
            )}
          </SettingRow>

          <SettingRow title="Shopify Connection" description="Admin API connection and store access">
            <StatusBadge status={isConnected ? "Connected" : "Not connected"} success={isConnected} />
          </SettingRow>

          <SettingRow title="Shopify Plan" description="Current subscription plan for this store">
            <div className="rounded-md border border-[var(--app-border)] bg-[var(--acr-panel)] px-4 py-2 text-sm font-medium text-[var(--app-text)]">
              {shopPlan}
            </div>
          </SettingRow>
        </SettingsSection>

        {/* Report delivery */}
        <SettingsSection title="Report Delivery">
          <SettingRow
            title="Email PDF report after audit"
            description="Receive the PDF report by email whenever an audit completes."
          >
            <Toggle
              label="Email PDF report after audit"
              checked={notificationsEnabled}
              onChange={handleNotificationsToggle}
            />
          </SettingRow>

          {notificationsEnabled && (
            <SettingRow
              title="Report Email"
              description="Defaults to your store admin email. Change it to send reports somewhere else."
            >
              <div className="relative w-full sm:w-72">
                <Mail
                  size={16}
                  className="absolute left-3 top-1/2 -translate-y-1/2 text-[var(--app-muted)]"
                />
                <input
                  type="email"
                  value={notificationEmail}
                  onChange={(event) => {
                    markDirty();
                    setNotificationEmail(event.target.value);
                  }}
                  placeholder="Enter report email"
                  className="w-full rounded-md border border-[var(--app-border)] bg-[var(--acr-panel)] py-2 pl-9 pr-3 text-sm text-[var(--app-text)] outline-none focus:border-[var(--app-green)]"
                />
              </div>
            </SettingRow>
          )}

          <SettingRow
            title="Report Language"
            description="Language used for audit recommendations and the PDF report."
          >
            <div className="relative w-full sm:w-72">
              <Languages
                size={16}
                className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-[var(--app-muted)]"
              />
              <select
                value={language}
                onChange={(event) => {
                  markDirty();
                  setLanguage(event.target.value);
                }}
                className="w-full rounded-md border border-[var(--app-border)] bg-[var(--acr-panel)] py-2 pl-9 pr-3 text-sm text-[var(--app-text)] outline-none focus:border-[var(--app-green)]"
              >
                {LANGUAGES.map((name) => (
                  <option key={name} value={name}>
                    {name}
                  </option>
                ))}
              </select>
            </div>
          </SettingRow>
        </SettingsSection>

        {/* Automation */}
        <SettingsSection title="Automation">
          <SettingRow
            title="Automatic audit"
            description={
              autoAuditEnabled && nextRunLabel
                ? `Automatically audits your full catalog. Next run: ${nextRunLabel}.`
                : "Automatically audits your full product catalog at your selected frequency."
            }
          >
            <div className="flex flex-col gap-3 sm:flex-row sm:items-center">
              <Toggle
                label="Automatic audit"
                checked={autoAuditEnabled}
                onChange={(value) => {
                  markDirty();
                  setAutoAuditEnabled(value);
                }}
              />

              {availableFrequencies.length > 1 ? (
                <select
                  value={autoAuditFrequency}
                  onChange={(e) => { markDirty(); setAutoAuditFrequency(e.target.value); }}
                  disabled={!autoAuditEnabled}
                  className="w-full rounded-md border border-[var(--app-border)] bg-[var(--acr-panel)] px-3 py-2 text-sm sm:w-36"
                >
                  {availableFrequencies.map((f) => <option key={f} value={f}>{frequencyLabels[f]}</option>)}
                </select>
              ) : (
                <span className="rounded-md border border-[var(--app-border)] bg-[var(--acr-panel)] px-3 py-2 text-sm font-semibold text-[var(--app-muted)]">
                  Monthly
                </span>
              )}
            </div>
          </SettingRow>

          <SettingRow
            title="Automatic re-audit"
            description="When an already-audited product is updated in Shopify, re-audit that product automatically."
          >
            <Toggle
              label="Automatic re-audit"
              checked={autoReauditEnabled}
              onChange={(value) => {
                markDirty();
                setAutoReauditEnabled(value);
              }}
            />
          </SettingRow>

          <div className="flex flex-col items-end gap-2 py-5">
            <button
              type="button"
              onClick={handleSave}
              disabled={isSaving || settingsError}
              className="rounded-md bg-[var(--app-green)] px-5 py-3 text-sm font-semibold text-white disabled:cursor-not-allowed disabled:opacity-60"
            >
              {isSaving ? "Saving…" : "Save Settings"}
            </button>

            {showSaved && (
              <p role="status" className="text-sm text-green-700">
                Settings saved successfully.
              </p>
            )}

            {(localError || serverError) && (
              <p role="alert" className="text-sm text-red-700">
                {localError || serverError}
              </p>
            )}
          </div>
        </SettingsSection>

        <div className="pb-8 pt-6 text-center text-xs text-[var(--app-muted)]">
          Agentic Commerce Readiness · Powered by Propero
        </div>
      </div>
    </main>
  );
}

// ── Helpers ──

function SettingsSection({ title, right, children }) {
  return (
    <section className="mb-6 overflow-hidden rounded-xl border border-[var(--app-border)] bg-white shadow-sm">
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-[var(--app-border)] px-5 py-5">
        <h2 className="text-sm font-bold uppercase tracking-wide text-[var(--app-text)]">
          {title}
        </h2>
        {right}
      </div>
      <div className="px-5">{children}</div>
    </section>
  );
}

function SettingRow({ title, description, children }) {
  return (
    <div className="flex flex-col gap-3 border-b border-[var(--app-border)] py-5 last:border-b-0 sm:flex-row sm:items-center sm:justify-between">
      <div className="min-w-0">
        <h3 className="text-sm font-medium text-[var(--app-text)]">{title}</h3>
        <p className="mt-1 max-w-2xl text-sm leading-5 text-[var(--app-muted)]">{description}</p>
      </div>
      <div className="w-full shrink-0 sm:w-auto">{children}</div>
    </div>
  );
}

function StatusBadge({ status, success = false }) {
  return (
    <span
      className={`inline-flex items-center gap-2 rounded-md border px-3 py-2 text-sm font-semibold ${
        success
          ? "border-green-200 bg-green-50 text-green-700"
          : "border-[var(--app-border)] bg-[var(--acr-panel)] text-[var(--app-muted)]"
      }`}
    >
      {success && <CheckCircle2 size={15} />}
      {status}
    </span>
  );
}

function Toggle({ checked, onChange, label }) {
  return (
    <button
      type="button"
      role="switch"
      aria-checked={checked}
      aria-label={label}
      onClick={() => onChange(!checked)}
      className={`relative h-6 w-11 rounded-full transition ${
        checked ? "bg-[var(--app-green)]" : "bg-gray-300"
      }`}
    >
      <span
        className={`absolute top-1 h-4 w-4 rounded-full bg-white shadow transition ${
          checked ? "left-6" : "left-1"
        }`}
      />
    </button>
  );
}