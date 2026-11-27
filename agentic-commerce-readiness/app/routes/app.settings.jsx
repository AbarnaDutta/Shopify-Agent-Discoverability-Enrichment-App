import { useLoaderData } from "react-router";
import { authenticate } from "../shopify.server";
import { useEffect, useRef, useState } from "react";
import {
  Bell,
  Bot,
  CalendarClock,
  CheckCircle2,
  Database,
  ExternalLink,
  FileSpreadsheet,
  Mail,
  RefreshCw,
  Save,
  Settings as SettingsIcon,
  Sparkles,
  Store,
  Upload,
  Download,
  Loader2,
} from "lucide-react";

const BACKEND_URL = "https://geo.properoapps.in/api";
const SETTINGS_KEY = "acr_settings";

const DEFAULT_SETTINGS = {
  auditCadence: "weekly",
  autoReaudit: true,
  notifications: true,
  notificationEmail: "",
  agentDiscovery: true,
  proxyStatus: true,
};

export const loader = async ({ request }) => {
  const { admin, session } = await authenticate.admin(request);

  if (!session?.shop) {
    throw new Response("Shopify session is missing.", { status: 401 });
  }

  try {
    const response = await admin.graphql(`
      query SettingsStoreDetails {
        shop {
          name
          email
          myshopifyDomain
          plan {
            publicDisplayName
          }
        }
      }
    `);

    const result = await response.json();

    if (result.errors?.length || !result.data?.shop) {
      console.error("Settings store query failed:", result.errors);
      throw new Response("Unable to fetch Shopify store details.", { status: 502 });
    }

    const shop = result.data.shop;

    return {
      shopName: shop.name,
      shopEmail: shop.email || " ",
      shopDomain: shop.myshopifyDomain || session.shop,
      shopPlan: shop.plan?.publicDisplayName || "Unavailable",
      isConnected: true,
    };
  } catch (error) {
    console.error("Settings loader error:", error);
    if (error instanceof Response) throw error;
    throw new Response("Unable to load Shopify store details.", { status: 500 });
  }
};

// ── Helpers for CSV Operations ──

function triggerDownload(csvContent, fileName) {
  const blob = new Blob([csvContent], { type: "text/csv;charset=utf-8;" });
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.setAttribute("download", fileName);
  document.body.appendChild(link);
  link.click();
  document.body.removeChild(link);
  URL.revokeObjectURL(url);
}

// Simple CSV Parser to handle quotes and commas correctly
function parseCSV(text) {
  const lines = text.split(/\r\n|\n/);
  const result = [];
  if (lines.length < 1) return result;

  // Parse headers
  const headers = lines[0].split(',').map(h => h.trim().replace(/^"|"$/g, ''));
  
  for (let i = 1; i < lines.length; i++) {
    if (!lines[i].trim()) continue;
    
    // Regex to split by comma, ignoring commas inside quotes
    const row = lines[i].match(/(".*?"|[^",\s]+)(?=\s*,|\s*$)/g) || [];
    const obj = {};
    headers.forEach((header, index) => {
      let val = row[index] || "";
      val = val.trim().replace(/^"|"$/g, '').replace(/""/g, '"'); // Remove outer quotes & unescape inner
      obj[header] = val;
    });
    result.push(obj);
  }
  return result;
}

export default function Settings({ onRelaunchTour }) {
  const loaderData = useLoaderData();
  const fileInputRef = useRef(null);

  const shopName = loaderData?.shopName || "Unavailable";
  const shopDomain = loaderData?.shopDomain || "Unavailable";
  const shopPlan = loaderData?.shopPlan || "Unavailable";
  const isConnected = loaderData?.isConnected === true;
  const shopEmail = loaderData?.shopEmail || "";

  const settingsKey = `${SETTINGS_KEY}:${shopDomain}`;

  const [settings, setSettings] = useState(() => ({
    ...DEFAULT_SETTINGS,
    notificationEmail: shopEmail,
  }));

  const [saved, setSaved] = useState(false);
  
  // State for CSV operations
  const [isImporting, setIsImporting] = useState(false);
  const [isExporting, setIsExporting] = useState(false);

  useEffect(() => {
    let storedSettings = {};
    try {
      const stored = localStorage.getItem(settingsKey);
      storedSettings = stored ? JSON.parse(stored) : {};
    } catch (error) {
      console.error("Unable to load settings:", error);
    }

    setSettings({
      ...DEFAULT_SETTINGS,
      ...storedSettings,
      notificationEmail: storedSettings?.notificationEmail?.trim() || shopEmail,
    });
  }, [shopEmail, settingsKey]);

  const updateSetting = (key, value) => {
    setSettings((previous) => ({ ...previous, [key]: value }));
    setSaved(false);
  };

  const saveSettings = () => {
    const notificationEmail = settings.notificationEmail.trim();
    if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(notificationEmail)) {
      alert("Please enter a valid notification email.");
      return;
    }

    const nextSettings = { ...settings, notificationEmail };
    try {
      localStorage.setItem(settingsKey, JSON.stringify(nextSettings));
      setSettings(nextSettings);
      setSaved(true);
      window.setTimeout(() => setSaved(false), 2500);
    } catch (error) {
      console.error("Unable to save settings:", error);
      alert("Unable to save settings.");
    }
  };

  const storeLabel = shopName || shopDomain || "Shopify store";

  // ── CSV Operations ──

  const handleDownloadTemplate = () => {
    // Basic template for bulk upload
    const template = "product_id,title,gtin_mpn,specifications\n" +
                     "gid://shopify/Product/123456789,Example Product,0123456789012,\"Material: Cotton, Size: Large\"";
    triggerDownload(template, "catalog-import-template.csv");
  };

  const handleExportCSV = async () => {
    if (!shopDomain || isExporting) return;
    setIsExporting(true);

    try {
      // Fetch the freshest data directly from the backend
      const response = await fetch(`${BACKEND_URL}/audits/latest?shop_domain=${encodeURIComponent(shopDomain)}`);
      
      if (!response.ok) {
        throw new Error("Could not fetch the latest audit report.");
      }

      const data = await response.json();
      const products = data.products || [];
      
      if (products.length === 0) {
        alert("No products found in the latest audit to export.");
        return;
      }

      // Build CSV Headers
      let csv = "Product ID,Product Title,Readiness Status,Issues Detected,Agent Readiness Notes\n";

      // Map through products and extract missing enrichments
      products.forEach((p) => {
        const id = p.product_id || "Unknown";
        const title = `"${(p.title || "").replace(/"/g, '""')}"`;
        
        const missing = p.missing_enrichments || [];
        
        // If no missing enrichments, mark as Ready
        const status = missing.length === 0 ? "Agent Ready" : "Needs Work";
        
        const issues = missing.map((m) => m.enrichment).join(" | ");
        const descriptions = missing.map((m) => m.why_it_matters_for_agents).join(" | ");

        csv += `${id},${title},${status},"${issues.replace(/"/g, '""')}","${descriptions.replace(/"/g, '""')}"\n`;
      });

      triggerDownload(csv, `audit-results-${new Date().toISOString().split('T')[0]}.csv`);
    } catch (error) {
      console.error("Export failed:", error);
      alert(error.message || "Failed to export audit results.");
    } finally {
      setIsExporting(false);
    }
  };

  const handleImportClick = () => {
    fileInputRef.current?.click();
  };

  const handleFileUpload = async (event) => {
    const file = event.target.files?.[0];
    if (!file) return;

    setIsImporting(true);

    try {
      const text = await file.text();
      const parsedData = parseCSV(text);

      if (parsedData.length === 0) {
        throw new Error("The uploaded CSV is empty or invalid.");
      }

      // Send to backend for processing. 
      // NOTE: You will need a corresponding endpoint on your FastAPI backend.
      const response = await fetch(`${BACKEND_URL}/shopify-app/import-catalog`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          shop_domain: shopDomain,
          products: parsedData
        })
      });

      if (!response.ok) {
        throw new Error("Backend rejected the CSV import.");
      }

      alert(`Successfully imported ${parsedData.length} products! Re-running audit recommended.`);
      
      // Optional: Automatically redirect to dashboard to run audit
      // window.location.href = "/app";

    } catch (error) {
      console.error("Import failed:", error);
      alert(error.message || "Failed to import CSV. Please check the format.");
    } finally {
      setIsImporting(false);
      if (fileInputRef.current) fileInputRef.current.value = ""; // Reset input
    }
  };

  return (
    <main className="min-h-screen bg-[var(--app-bg)] px-5 py-8 sm:px-8">
      <div className="mx-auto max-w-5xl">

        {/* Page heading */}
        <div className="mb-8">
          <div className="mb-2 flex items-center gap-2">
            <SettingsIcon size={22} className="text-[var(--app-text)]" />
            <h1 className="text-2xl font-bold text-[var(--app-text)]">Settings</h1>
          </div>
          <p className="text-sm text-[var(--app-muted)]">
            Configure Shopify store access, automated audit cadences, and machine-readable agent files.
          </p>
        </div>

        {/* Store Section */}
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

        {/* Audit settings */}
        <SettingsSection title="Audit Settings">
          <SettingRow title="Audit frequency" description="How often agent crawlers re-evaluate your entire catalog">
            <select
              value={settings.auditCadence}
              onChange={(event) => updateSetting("auditCadence", event.target.value)}
              className="min-w-52 rounded-md border border-[var(--app-border)] bg-[var(--acr-panel)] px-3 py-2 text-sm text-[var(--app-text)] outline-none focus:border-[var(--app-green)]"
            >
              <option value="manual">Manual</option>
              <option value="daily">Daily</option>
              <option value="weekly">Weekly (Recommended)</option>
              <option value="monthly">Monthly</option>
            </select>
          </SettingRow>

          <SettingRow title="Automatic re-audit" description="Re-scan items immediately whenever product taxonomy or inventory updates">
            <Toggle checked={settings.autoReaudit} onChange={(value) => updateSetting("autoReaudit", value)} />
          </SettingRow>

          <SettingRow title="Audit notifications" description="Receive executive alerts when critical purchase blockers are flagged">
            <Toggle checked={settings.notifications} onChange={(value) => updateSetting("notifications", value)} />
          </SettingRow>

          <SettingRow title="Audit Notification Email" description="Email address used for audit notifications">
            <div className="relative w-full sm:w-72">
              <Mail size={16} className="absolute left-3 top-1/2 -translate-y-1/2 text-[var(--app-muted)]" />
              <input
                type="email"
                value={settings.notificationEmail}
                onChange={(event) => updateSetting("notificationEmail", event.target.value)}
                placeholder="Enter notification email"
                className="w-full rounded-md border border-[var(--app-border)] bg-[var(--acr-panel)] py-2 pl-9 pr-3 text-sm text-[var(--app-text)] outline-none focus:border-[var(--app-green)]"
              />
            </div>
          </SettingRow>
          <div className="mt-6 flex justify-end">
            <button
              type="button"
              onClick={saveSettings}
              className="relative -top-2 rounded-md bg-[var(--app-green)] px-5 py-3 text-sm font-semibold text-white"
            >
              Save Settings
            </button>
          </div>

          {saved && (
            <p role="status" className="mt-3 text-right text-sm text-green-700">
              Settings saved successfully.
            </p>
          )}
        </SettingsSection>

        {/* ── FUNCTIONAL: Catalog Data & CSV Operations ── */}
        <SettingsSection 
          title="Catalog Data & CSV Operations" 
          right={<span className="text-sm text-[var(--app-muted)]">Spreadsheet Import / Export</span>}
        >
          {/* Hidden input for file upload */}
          <input 
            type="file" 
            accept=".csv" 
            ref={fileInputRef} 
            onChange={handleFileUpload} 
            className="hidden" 
          />

          <SettingRow
            title="Import Products from CSV"
            description="Bulk upload products with GTINs, MPNs, specifications, and attributes for instant audit scoring."
          >
            <div className="flex flex-wrap items-center gap-3">
              <button
                type="button"
                onClick={handleDownloadTemplate}
                className="inline-flex items-center gap-2 rounded-md border border-[var(--app-border)] bg-white px-4 py-2 text-sm font-semibold text-[var(--app-text)] transition-colors hover:bg-[var(--acr-panel)]"
              >
                <FileSpreadsheet size={16} className="text-[var(--app-muted)]" />
                Download Template
              </button>
              <button
                type="button"
                onClick={handleImportClick}
                disabled={isImporting}
                className="inline-flex items-center gap-2 rounded-md border border-[var(--app-border)] bg-white px-4 py-2 text-sm font-semibold text-[var(--app-text)] transition-colors hover:bg-[var(--acr-panel)] disabled:opacity-50"
              >
                {isImporting ? <Loader2 size={16} className="animate-spin text-[var(--app-muted)]" /> : <Upload size={16} className="text-[var(--app-muted)]" />}
                {isImporting ? "Importing..." : "Import CSV"}
              </button>
            </div>
          </SettingRow>

          <SettingRow
            title="Export Audit Results in CSV Format"
            description="Download comprehensive spreadsheet reports including detected blockers, item readiness scores, and store summaries."
          >
            <div>
              <button
                type="button"
                onClick={handleExportCSV}
                disabled={isExporting}
                className="inline-flex items-center gap-2 rounded-md border border-[var(--app-border)] bg-white px-4 py-2 text-sm font-semibold text-[var(--app-text)] transition-colors hover:bg-[var(--acr-panel)] disabled:opacity-50"
              >
                {isExporting ? <Loader2 size={16} className="animate-spin text-[var(--app-muted)]" /> : <Download size={16} className="text-[var(--app-muted)]" />}
                {isExporting ? "Exporting..." : "Export Audit CSVs"}
              </button>
            </div>
          </SettingRow>
        </SettingsSection>

        <div className="pb-8 pt-6 text-center text-xs text-[var(--app-muted)]">
          Agentic Commerce Readiness · Powered by Propero
        </div>
      </div>
    </main>
  );
}

// Keep your existing helper components below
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
    <span className={`inline-flex items-center gap-2 rounded-md border px-3 py-2 text-sm font-semibold ${success ? "border-green-200 bg-green-50 text-green-700" : "border-[var(--app-border)] bg-[var(--acr-panel)] text-[var(--app-muted)]"}`}>
      {success && <CheckCircle2 size={15} />}
      {status}
    </span>
  );
}

function Toggle({ checked, onChange }) {
  return (
    <button
      type="button"
      role="switch"
      aria-checked={checked}
      onClick={() => onChange(!checked)}
      className={`relative h-6 w-11 rounded-full transition ${checked ? "bg-[var(--app-green)]" : "bg-gray-300"}`}
    >
      <span className={`absolute top-1 h-4 w-4 rounded-full bg-white shadow transition ${checked ? "left-6" : "left-1"}`} />
    </button>
  );
}