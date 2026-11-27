import React from 'react';
import {
  Globe, Store, CheckCircle2, XCircle, ShieldCheck, Database, Cpu,
  BarChart3, Code2, AlertTriangle, FileText, RefreshCw
} from 'lucide-react';

/* ------------------------------------------------------------------ */
/* DATA — mirrors scoring_rubric.py / deterministic_checks.py          */
/* mode: R = rules only, AI = LLM only, R+AI = rules merged with LLM   */
/* ------------------------------------------------------------------ */

const CATEGORIES = [
  {
    icon: <Globe />, title: 'UCP Commerce Flows', severity: 'Critical Severity',
    items: [
      { title: 'Stable IDs & URLs', mode: 'R', level: 'Product', desc: 'Product has an id and a valid handle/URL slug. A missing id fails; other problems are partial.' },
      { title: 'Variant Selection', mode: 'R', level: 'Product', desc: 'Every option is named and every variant has a complete, unique option combination. N/A for a single default variant.' },
      { title: 'Pricing Clarity', mode: 'R', level: 'Product', desc: 'Every variant has a numeric price. Missing, non-numeric or negative prices are errors; a price of 0 is a soft signal (partial only).' },
      { title: 'Availability Signals', mode: 'R', level: 'Product', desc: 'Every variant exposes an available/availableForSale boolean. Sold out is NOT a defect.' },
      { title: 'Sales Channel Publication', mode: 'R', level: 'Product', desc: 'Product is ACTIVE, published to at least one sales channel and has an Online Store URL. N/A when channel data is unavailable.' },
      { title: 'Fulfillment Context', mode: 'R', level: 'Store', desc: 'At least one active shipping method or pickup location AND one destination zone/country. N/A for digital-only catalogs.' },
    ],
  },
  {
    icon: <Cpu />, title: 'MCP Knowledge', severity: 'High Severity',
    items: [
      { title: 'Product Understanding', mode: 'AI', level: 'Product', desc: 'States what the product is (core), who/what it is for, and, only for sets/kits/bundles, what is included. Fails only when product type is unclear. An empty description is an automatic fail.' },
      { title: 'Product Clarity', mode: 'AI', level: 'Product', desc: 'Has usage, size/fit, care, ingredients or specs, and no unqualified medical or financial claims. An empty description is an automatic fail.' },
      { title: 'Product Category & Type', mode: 'R+AI', level: 'Product', desc: 'Taxonomy category is assigned (when available) and product_type is non-empty and not generic (e.g. "shop", "other").' },
      { title: 'Policy Semantics', mode: 'AI', level: 'Store', desc: 'Refund policy states a time window and at least one exception; shipping policy states covered regions. Fails only when both window and exception are missing.' },
      { title: 'FAQ & Help Content', mode: 'R', level: 'Store', desc: 'A FAQ/help page (30+ words), or FAQ metaobject entries, must exist. A menu link alone is only partial.' },
    ],
  },
  {
    icon: <Database />, title: 'Catalog Enrichment', severity: 'Moderate Severity',
    items: [
      { title: 'Identifiers', mode: 'R', level: 'Product', desc: 'Every variant has a unique SKU (case-insensitive); GTIN-format barcodes pass check-digit validation; barcodes are not mixed present/absent.' },
      { title: 'Rich Attributes', mode: 'AI', level: 'Product', desc: 'Every concrete spec in the description (material, dimensions, capacity…) also exists as a metafield. N/A when no specs are stated or metafields were not supplied.' },
      { title: 'Variant Hygiene', mode: 'R', level: 'Product', desc: 'No generic option names (Title, Option1, Custom1…), placeholder values (Default Title) or inconsistently spelled values. N/A for a single default variant.' },
      { title: 'Media Quality', mode: 'R', level: 'Product', desc: 'At least one image exists and every image has alt text. No image = fail; missing alt = partial.' },
      { title: 'Catalog Consistency', mode: 'R', level: 'Store', desc: 'Within the same taxonomy category/product type: same option names, metafield keys, metafield types and units. Fail when 90%+ of comparable products are affected.' },
    ],
  },
  {
    icon: <ShieldCheck />, title: 'Safety & Policies', severity: 'Critical Severity',
    items: [
      { title: 'Product Guardrails', mode: 'R', level: 'Product', desc: 'N/A unless the product looks risky (age-restricted, supplements, medical, financial, weapons). Then a populated age-limit or warning metafield must exist.' },
      { title: 'Store Guardrails', mode: 'R', level: 'Store', desc: 'Only when risky products exist: a store-level age/region restriction metafield or policy text. N/A otherwise.' },
      { title: 'Legal Pages', mode: 'R', level: 'Store', desc: 'Privacy, refund and terms policies (plus shipping if products ship) each have 10+ words and no placeholder text.' },
      { title: 'Contact & Brand', mode: 'R', level: 'Store', desc: 'A public contact channel (page, menu or contact policy) and brand/about content (page, brand or shop description).' },
      { title: 'Fulfillment Context', mode: 'R', level: 'Store', shared: 'UCP Commerce Flows', desc: 'Active shipping method or pickup, destination zone, pickup instructions, and a delivery timeframe in the shipping policy.' },
      { title: 'Policy Semantics', mode: 'AI', level: 'Store', shared: 'MCP Knowledge', desc: 'Refund window and exceptions; shipping regions.' },
      { title: 'FAQ & Help Content', mode: 'R', level: 'Store', shared: 'MCP Knowledge', desc: 'FAQ/help page or FAQ metaobject entries exist.' },
    ],
  },
];

const VERDICTS = [
  { name: 'Pass', pts: '1.0', color: '#008060', desc: 'Every applicable requirement is satisfied.' },
  { name: 'Partial', pts: '0.5', color: '#9A6700', desc: 'Some requirements fail, but the purpose of the check is still met.' },
  { name: 'Fail', pts: '0.0', color: '#D72C0D', desc: 'A core requirement fails and the purpose is not achieved.' },
  { name: 'NA', pts: 'excluded', color: '#6D7175', desc: 'Not applicable, or data was unavailable. Never counted as a defect.' },
];

const PRIORITY = [
  { cat: 'Critical (UCP, Safety)', fail: 'High', partial: 'High' },
  { cat: 'High (MCP Knowledge)', fail: 'High', partial: 'Medium' },
  { cat: 'Moderate (Catalog)', fail: 'Medium', partial: 'Low' },
];

const DISCOVERY = [
  { file: '/agents.md', desc: 'Canonical agent guide: UCP/MCP references, policy links, brand identity, shopping guidance.' },
  { file: '/llms.txt', desc: 'Brand summary; should link to agents.md and not simply mirror it.' },
  { file: '/llms-full.txt', desc: 'Deep context: hero products, collections and supporting pages.' },
  { file: '/.well-known/ucp', desc: 'Universal Commerce Protocol manifest.' },
];

const SAFEGUARDS = [
  { title: 'Partial data is never a defect', desc: 'Truncated variants, images or metafields downgrade results to partial or NA. Missing store context makes store checks NA.' },
  { title: 'Unregistered issues are not scored', desc: 'If the AI only reports issue types that are not in the issue registry, the check is set to NA instead of penalising the store.' },
  { title: 'Repeatable AI runs', desc: 'Temperature 0, fixed seed and a fixed rubric. Gemini calls retry up to 5 times with backoff, then fall back to Bedrock (Claude).' },
  { title: 'Multi-product rollup', desc: 'When more than one product fails the same check, a store-level recommendation is added listing the affected products.' },
  { title: 'Reports in 5 languages', desc: 'The PDF report is available in English, German, French, Spanish and Japanese.' },
];

const MODE_STYLE = {
  'R': { label: 'Rules', cls: 'text-[#008060] bg-[#E3F1ED] border-[#6ee7b7]' },
  'AI': { label: 'AI', cls: 'text-[#9A6700] bg-[#FFF4D6] border-[#FFE0A3]' },
  'R+AI': { label: 'Rules + AI', cls: 'text-[#202223] bg-[#F1F2F3] border-[#E1E3E5]' },
};

const card = 'bg-white rounded-2xl border border-[#E1E3E5] shadow-[0_2px_8px_rgba(0,0,0,0.04)]';

export default function KnowMore() {
  return (
    <div className="min-h-screen rounded-xl bg-[var(--acr-cream)] pb-24 pt-6 text-[var(--acr-black)]">
      <div className="mx-auto max-w-[1400px] px-4 md:px-6 space-y-12">

        {/* HERO */}
        <section className={`text-center space-y-3 pt-8 p-10 ${card}`}>
          <div className="text-[13px] font-extrabold uppercase tracking-[0.14em] text-[#E87500]">Audit Architecture</div>
          <h1 className="text-[32px] font-extrabold text-[#111111] tracking-tight">How Our Scoring Engine Works</h1>
          <p className="text-[17px] text-[#5F6F85] max-w-3xl mx-auto leading-relaxed">
            Your store is evaluated with 20 checks across 4 categories. 15 are strict rule-based checks, 4 need AI judgment, and 1 combines both. Here is exactly how the rubric measures your agentic readiness.
          </p>
        </section>

        {/* PIPELINE */}
        <section className={`flex flex-col md:flex-row items-center justify-center gap-4 md:gap-8 p-8 ${card}`}>
          <WorkflowStep icon={<Store />} title="Shopify Store" desc="Products, variants, metafields, policies, pages & delivery settings" />
          <Arrow />
          <WorkflowStep icon={<Code2 />} title="Deterministic Checks" desc="IDs, prices, SKUs, GTINs, images, policies, shipping, consistency" />
          <Arrow />
          <WorkflowStep icon={<Cpu />} title="LLM Analysis" desc="Gemini or Claude (Bedrock) judges meaning & clarity against a fixed rubric" />
          <Arrow />
          <WorkflowStep icon={<BarChart3 />} title="Score Aggregation" desc="Pass / Partial / Fail averaged into 4 category scores and an overall score" />
          <Arrow />
          <WorkflowStep icon={<FileText />} title="Recommendations" desc="Prioritised fixes per product and store, exportable as a PDF report" />
        </section>

        {/* COMPARISON */}
        <section className="grid md:grid-cols-2 gap-6">
          <div className={`${card} border-t-4 border-t-[#D72C0D] p-8`}>
            <h3 className="text-[#D72C0D] font-bold text-lg flex items-center gap-2 mb-5"><XCircle size={22} /> Common Gaps</h3>
            <ul className="space-y-4 text-sm font-medium text-[#202223]">
              {[
                'Missing product id or handle, missing or non-numeric prices (a price of 0 is flagged as partial)',
                'Missing or duplicate SKUs, invalid GTIN check digits',
                'No product image (fail) or images without alt text (partial)',
                'Empty descriptions, or unqualified medical/financial claims',
                'Refund policy without a time window or exceptions; shipping policy without regions',
                'Missing, empty or placeholder privacy, refund, terms or shipping policies',
                'Generic option names such as "Title" or "Option1"',
                'Products not ACTIVE or not published to any sales channel',
              ].map((t) => <Li key={t} Icon={XCircle} color="#D72C0D">{t}</Li>)}
            </ul>
          </div>
          <div className={`${card} border-t-4 border-t-[#008060] p-8`}>
            <h3 className="text-[#008060] font-bold text-lg flex items-center gap-2 mb-5"><CheckCircle2 size={22} /> Passing the Rubric</h3>
            <ul className="space-y-4 text-sm font-medium text-[#202223]">
              {[
                'Every variant exposes a boolean `available` value (sold out is fine)',
                'Descriptions state what the product is and who or what it is for',
                'Specs written in the description also exist as metafields',
                'Every variant has a unique SKU and valid barcodes',
                'Legal pages have enough text and no placeholders',
                'A FAQ/help page, contact channel and brand/about content exist',
                'At least one active shipping method and destination zone',
                'Similar products share option names, metafield keys, types and units',
              ].map((t) => <Li key={t} Icon={CheckCircle2} color="#008060">{t}</Li>)}
            </ul>
          </div>
        </section>

        {/* CATEGORIES */}
        <section className="space-y-8 pt-4">
          <Heading
            title={<>The 4 Scoring <span className="text-[#E87500]">Categories</span></>}
            sub="Every check belongs to a category. Category severity sets the priority of the resulting recommendation. Tags show whether a check uses rules, AI, or both, and whether it runs per product or once for the store."
          />
          <div className="grid md:grid-cols-2 gap-6">
            {CATEGORIES.map((c) => <AnalysisCard key={c.title} {...c} />)}
          </div>
        </section>

        {/* SCORING */}
        <section className="space-y-8 pt-4">
          <Heading
            title={<>How the <span className="text-[#E87500]">Scoring</span> Works</>}
            sub="Your readiness score is calculated mathematically from pass, partial, fail and NA verdicts. The AI never calculates scores."
          />
          <div className={`${card} overflow-hidden`}>
            <Phase
              icon={<Code2 size={24} />} n="01" title="Deterministic Validation" tag="The Foundation"
              text="Rule-based checks run against the raw Shopify payload. No AI is used here, and 15 of the 20 checks are decided this way."
              dot="#008060"
              bullets={[
                'SKUs are present, unique and GTIN barcodes pass check-digit validation.',
                'Prices are numeric and not negative; zero prices are flagged for confirmation.',
                'Option names, values and variant combinations are valid and unique.',
                'Images exist and every image has alt text.',
                'Policies, shipping zones, FAQ, contact and brand content exist.',
                'Products are grouped by category/product type to compare options, metafield keys, types and units.',
              ]}
            />
            <Phase
              icon={<Cpu size={24} />} n="02" title="LLM Semantic Analysis" tag="The Differentiator"
              text="Checks that need human-like judgment go to an LLM (Gemini, Claude on Bedrock, OpenAI or Ollama) which evaluates against the fixed rubric and must cite evidence from your data."
              dot="#FFB100"
              bullets={[
                'Product Understanding: does the text say what the product is, who it is for, and what a set includes?',
                'Product Clarity: usage, care or specs present, and medical/financial claims carry a disclaimer?',
                'Rich Attributes: specs in the description also exist as metafields?',
                'Policy Semantics: refund time window and exceptions; shipping regions.',
                'Product Category & Type: AI verdict is merged with the rule-based result (the stricter verdict wins).',
              ]}
            />
            <Phase
              last icon={<BarChart3 size={24} />} n="03" title="Score Computation" tag="The Advantage"
              text="Verdicts become points: Pass (1.0), Partial (0.5), Fail (0.0). NA is excluded. Product checks are averaged across all products, then checks are averaged within a category, then the four category scores are averaged equally for the overall score."
              extra={
                <div className="space-y-4">
                  <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
                    {VERDICTS.map((v) => (
                      <div key={v.name} className="bg-white border border-[#E1E3E5] rounded-xl p-3">
                        <div className="text-sm font-extrabold" style={{ color: v.color }}>{v.name} <span className="font-semibold text-[#6D7175]">({v.pts})</span></div>
                        <p className="text-xs text-[#6D7175] mt-1 leading-snug">{v.desc}</p>
                      </div>
                    ))}
                  </div>
                  <div className="bg-white border border-[#E1E3E5] rounded-xl p-4 text-sm text-[#202223] overflow-x-auto">
                    <div className="flex items-center gap-2 font-bold mb-3"><AlertTriangle size={16} className="text-[#FFB100]" /> Recommendation priority</div>
                    <table className="w-full text-left text-xs">
                      <thead className="text-[#6D7175]"><tr><th className="py-1">Category severity</th><th>Fail</th><th>Partial</th></tr></thead>
                      <tbody className="font-medium">
                        {PRIORITY.map((p) => (
                          <tr key={p.cat} className="border-t border-[#E1E3E5]"><td className="py-2">{p.cat}</td><td>{p.fail}</td><td>{p.partial}</td></tr>
                        ))}
                      </tbody>
                    </table>
                    <p className="text-xs text-[#6D7175] mt-3">Pass and NA never produce a recommendation. Score bands in the report: 60+ strong, 40-59 fair, below 40 weak.</p>
                  </div>
                </div>
              }
            />
          </div>
        </section>

        {/* AGENT DISCOVERY */}
        <section className="space-y-8 pt-4">
          <Heading
            title={<>Agent <span className="text-[#E87500]">Discovery</span> Files</>}
            sub="Alongside the scored checks, we fetch your public agent-discovery endpoints and report how far each has moved from Shopify's default template. These add recommendations but do not change the 4 category scores."
          />
          <div className="grid md:grid-cols-2 gap-6">
            <div className={`${card} p-6 space-y-3`}>
              {DISCOVERY.map((d) => (
                <div key={d.file} className="bg-[#F8F9FA] p-4 rounded-xl border border-[#E1E3E5]">
                  <h4 className="font-bold text-[13px] text-[#202223] mb-1">{d.file}</h4>
                  <p className="text-xs text-[#6D7175] leading-relaxed">{d.desc}</p>
                </div>
              ))}
            </div>
            <div className={`${card} p-6 space-y-4`}>
              <h3 className="font-extrabold text-[#202223] text-[15px]">Customization levels</h3>
              <ul className="space-y-3 text-sm font-medium text-[#202223]">
                <li><b>Empty:</b> fewer than 25 words.</li>
                <li><b>Default skeleton:</b> mostly Shopify boilerplate (under 150 words).</li>
                <li><b>Lightly customized:</b> boilerplate plus some added content.</li>
                <li><b>Heavily customized:</b> brand and product-specific content.</li>
              </ul>
              <p className="text-xs text-[#6D7175] leading-relaxed">
                llms.txt and llms-full.txt that are over 90% identical to agents.md are flagged as mirrors. agents.md is also checked for policy links, brand identity and shopping guidance.
              </p>
            </div>
          </div>
        </section>

        {/* SAFEGUARDS */}
        <section className="space-y-8 pt-4">
          <Heading title={<>Built-in <span className="text-[#E87500]">Safeguards</span></>} sub="Rules that keep results fair and repeatable." />
          <div className="grid md:grid-cols-2 lg:grid-cols-3 gap-6">
            {SAFEGUARDS.map((s) => (
              <div key={s.title} className={`${card} p-6`}>
                <div className="flex items-center gap-2 mb-2 text-[#202223]"><RefreshCw size={16} /><h4 className="font-extrabold text-[14px]">{s.title}</h4></div>
                <p className="text-xs text-[#6D7175] leading-relaxed">{s.desc}</p>
              </div>
            ))}
          </div>
        </section>
      </div>
    </div>
  );
}

// Reusable Components

function Arrow() {
  return <div className="text-[#6D7175] hidden md:block">→</div>;
}

function Li({ Icon, color, children }) {
  return (
    <li className="flex items-start gap-3 bg-[#F8F9FA] border border-[#E1E3E5] rounded-xl px-4 py-3">
      <Icon size={18} className="mt-0.5 shrink-0" style={{ color }} /> {children}
    </li>
  );
}

function Heading({ title, sub }) {
  return (
    <div className="text-center">
      <h2 className="text-[26px] font-extrabold text-[#202223] tracking-tight">{title}</h2>
      <p className="text-[#6D7175] mt-2 max-w-3xl mx-auto text-sm leading-relaxed">{sub}</p>
    </div>
  );
}

function WorkflowStep({ icon, title, desc }) {
  return (
    <div className="flex flex-col items-center text-center max-w-[180px]">
      <div className="w-16 h-16 bg-[#F8F9FA] text-[#202223] border border-[#E1E3E5] rounded-2xl flex items-center justify-center mb-3">
        {React.cloneElement(icon, { size: 28 })}
      </div>
      <h4 className="font-bold text-[#202223] text-sm">{title}</h4>
      <p className="text-xs text-[#6D7175] mt-1 leading-snug">{desc}</p>
    </div>
  );
}

function Phase({ icon, n, title, tag, text, bullets, dot, extra, last }) {
  return (
    <div className={`p-8 flex flex-col md:flex-row gap-8 ${last ? 'bg-[#FAFAFA]' : 'border-b border-[#E1E3E5]'}`}>
      <div className="md:w-1/3">
        <div className={`w-12 h-12 ${last ? 'bg-white' : 'bg-[#F8F9FA]'} border border-[#E1E3E5] text-[#202223] rounded-lg flex items-center justify-center mb-4`}>{icon}</div>
        <span className="text-[11px] font-bold text-[#6D7175] tracking-wider uppercase">Phase {n}</span>
        <h3 className="text-lg font-extrabold text-[#202223] mt-1">{title}</h3>
        <p className="text-[#E87500] text-sm font-semibold mt-0.5">{tag}</p>
      </div>
      <div className="md:w-2/3">
        <p className="mb-4 text-sm text-[#6D7175] leading-relaxed">{text}</p>
        {bullets && (
          <ul className="space-y-2 text-sm text-[#202223] font-medium bg-[#F8F9FA] p-4 rounded-xl border border-[#E1E3E5]">
            {bullets.map((b) => (
              <li key={b} className="flex gap-2.5">
                <div className="w-1.5 h-1.5 rounded-full mt-1.5 shrink-0" style={{ background: dot }} /> {b}
              </li>
            ))}
          </ul>
        )}
        {extra}
      </div>
    </div>
  );
}

function AnalysisCard({ icon, title, severity, items }) {
  const severityColors = {
    'Critical Severity': 'text-[#D72C0D] bg-[#FFF0EF] border-[#FFC9C5]',
    'High Severity': 'text-[#9A6700] bg-[#FFF4D6] border-[#FFE0A3]',
    'Moderate Severity': 'text-[#6D7175] bg-[#F1F2F3] border-[#E1E3E5]',
  };

  return (
    <div className={`${card} p-6 hover:shadow-md transition-shadow flex flex-col h-full`}>
      <div className="flex items-center justify-between mb-6">
        <div className="flex items-center gap-3">
          <div className="p-2 bg-[#F8F9FA] text-[#202223] border border-[#E1E3E5] rounded-lg">
            {React.cloneElement(icon, { size: 20 })}
          </div>
          <h3 className="font-extrabold text-[#202223] text-[15px]">{title}</h3>
        </div>
        <span className={`text-[10px] font-bold px-2 py-1 rounded-md border ${severityColors[severity]}`}>
          {severity.split(' ')[0]}
        </span>
      </div>
      <div className="space-y-3 flex-grow">
        {items.map((item) => (
          <div key={item.title} className="bg-[#F8F9FA] p-4 rounded-xl border border-[#E1E3E5]">
            <div className="flex items-center justify-between gap-2 mb-1">
              <h4 className="font-bold text-[13px] text-[#202223]">{item.title}</h4>
              <div className="flex gap-1.5 shrink-0">
                <span className="text-[10px] font-bold px-1.5 py-0.5 rounded border text-[#6D7175] bg-white border-[#E1E3E5]">{item.level}</span>
                <span className={`text-[10px] font-bold px-1.5 py-0.5 rounded border ${MODE_STYLE[item.mode].cls}`}>{MODE_STYLE[item.mode].label}</span>
              </div>
            </div>
            <p className="text-xs text-[#6D7175] leading-relaxed">{item.desc}</p>
            {item.shared && <p className="text-[11px] text-[#9A6700] mt-1.5">Also scored under {item.shared}.</p>}
          </div>
        ))}
      </div>
    </div>
  );
}
