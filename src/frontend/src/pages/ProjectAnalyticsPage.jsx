import { useEffect, useState } from "react";
import { KpiStrip } from "../components/KpiStrip";
import { Link, useParams } from "react-router-dom";
import { decodeId, encodeId } from "../lib/idCodec";
import {
  BarChart3,
  Bot,
  CheckCircle2,
  FileDiff,
  PieChart,
  ShieldAlert,
  Target,
} from "lucide-react";
import {
  Cell,
  Legend,
  Pie,
  PieChart as RechartsPieChart,
  Bar,
  BarChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";

import { useAuth } from "../auth/AuthContext";
import { useOptionalActiveProject } from "../context/ActiveProjectContext";
// Standalone layout — no ScreenFrame needed
import { ApiError, getProject, getProjectAnalytics } from "../lib/api";

const CHANGE_TYPE_COLORS = { Added: "#1D5FBF", Removed: "#C4242A", Modified: "#6B6B6B" };
const REVIEW_STATUS_COLORS = { Open: "#D4D4D4", "In Review": "#6B6B6B", Resolved: "#2E7D32" };
const RISK_COLORS = { Low: "#D4D4D4", Medium: "#92400E", High: "#C4242A" };
const AI_COLORS = { Generated: "#3D3D3D", Pending: "#D4D4D4", Failed: "#C4242A" };

function toChartData(obj, labelMap = {}) {
  return Object.entries(obj)
    .map(([key, value]) => ({
      name: labelMap[key] || key.replace(/_/g, " ").replace(/\b\w/g, (c) => c.toUpperCase()),
      value,
    }))
    .filter((item) => item.value > 0);
}

function MiniPieChart({ data, colors, title, icon: Icon }) {
  if (data.length === 0) {
    return (
      <div className="flex flex-col items-center justify-center py-8">
        <p className="text-[12px] font-semibold text-[#6B6B6B] ">{title}</p>
        <p className="text-[12px] text-[#6B6B6B] mt-1">No data yet</p>
      </div>
    );
  }

  return (
    <div className="text-center">
      <p className="flex items-center justify-center gap-1 text-[12px] font-semibold text-[#6B6B6B] mb-1">
        {Icon ? <Icon size={12} /> : null}
        {title}
      </p>
      <ResponsiveContainer width="100%" height={190}>
        <RechartsPieChart>
          <Pie
            data={data}
            cx="50%"
            cy="50%"
            innerRadius={48}
            outerRadius={76}
            paddingAngle={3}
            dataKey="value"
          >
            {data.map((entry) => (
              <Cell key={entry.name} fill={colors[entry.name] || "#D4D4D4"} />
            ))}
          </Pie>
          <Tooltip
            contentStyle={{
              background: "#FFFFFF",
              border: "1px solid #E6E6E6",
              borderRadius: "8px",
              fontSize: "12px",
              boxShadow: "none"
            }}
          />
        </RechartsPieChart>
      </ResponsiveContainer>
      <ul className="mt-2 grid gap-1.5 text-left list-none p-0 m-0">
        {data.map((entry) => (
          <li key={entry.name} className="flex items-center gap-2 text-[13px]">
            <span aria-hidden="true" className="w-2 h-2 rounded-full shrink-0" style={{ background: colors[entry.name] || "#D4D4D4" }} />
            <span className="flex-1 text-[#3D3D3D]">{entry.name}</span>
            <span className="tabular-nums font-medium text-[#0A0A0A]">{entry.value}</span>
          </li>
        ))}
      </ul>
    </div>
  );
}

function DocumentBarChart({ data }) {
  if (data.length === 0) {
    return (
      <div className="flex items-center justify-center py-8">
        <p className="text-[12px] text-[#6B6B6B]">No document data yet</p>
      </div>
    );
  }

  const chartData = data.map((doc) => ({
    name: doc.title.length > 24 ? doc.title.slice(0, 23) + "…" : doc.title,
    "Total Changes": doc.total_changes,
    Resolved: doc.resolved,
  }));

  return (
    <ResponsiveContainer width="100%" height={260}>
      <BarChart data={chartData} margin={{ top: 10, right: 20, left: 0, bottom: 4 }}>
        <CartesianGrid vertical={false} stroke="#F0F0F0" />
        <XAxis
          dataKey="name"
          tick={{ fontSize: 12, fill: "#3D3D3D" }}
          interval={0}
          tickLine={false}
        />
        <YAxis tick={{ fontSize: 12, fill: "#6B6B6B" }} allowDecimals={false} axisLine={false} tickLine={false} />
        <Tooltip
          contentStyle={{
            background: "#FFFFFF",
            border: "1px solid #E6E6E6",
            borderRadius: "8px",
            fontSize: "12px",
            boxShadow: "none"
          }}
        />
        <Legend wrapperStyle={{ fontSize: "13px" }} />
        <Bar dataKey="Total Changes" fill="#1D5FBF" radius={[3, 3, 0, 0]} maxBarSize={48} />
        <Bar dataKey="Resolved" fill="#A9C4EC" radius={[3, 3, 0, 0]} maxBarSize={48} />
      </BarChart>
    </ResponsiveContainer>
  );
}

export function ProjectAnalyticsPage() {
  const { logout, token } = useAuth();
  const { setActiveProject } = useOptionalActiveProject();
  const { projectId: rawProjectId } = useParams();
  const projectId = decodeId(rawProjectId);
  const projectPath = projectId ? `/projects/${encodeId(projectId)}` : "/dashboard";
  const [project, setProject] = useState(null);
  const [analytics, setAnalytics] = useState(null);
  const [isLoading, setIsLoading] = useState(true);
  const [error, setError] = useState("");

  useEffect(() => {
    let isCurrent = true;

    async function loadAnalytics() {
      setIsLoading(true);
      setError("");

      if (!Number.isInteger(projectId) || projectId <= 0) {
        setIsLoading(false);
        setError("Invalid project ID format.");
        return;
      }

      try {
        const [projectPayload, analyticsPayload] = await Promise.all([
          getProject(token, projectId),
          getProjectAnalytics(token, projectId),
        ]);

        if (!isCurrent) return;
        setProject(projectPayload);
        if (projectPayload?.id) {
          setActiveProject({ id: projectPayload.id, name: projectPayload.name });
        }
        setAnalytics(analyticsPayload);
      } catch (loadError) {
        if (loadError instanceof ApiError && loadError.status === 401) {
          logout();
          return;
        }
        if (isCurrent) setError(loadError.message);
      } finally {
        if (isCurrent) setIsLoading(false);
      }
    }

    void loadAnalytics();
    return () => { isCurrent = false; };
  }, [logout, projectId, token]);

  const changeTypeData = analytics ? toChartData(analytics.change_types) : [];
  const reviewStatusData = analytics
    ? toChartData(analytics.review_status, { in_review: "In Review" })
    : [];
  const riskData = analytics ? toChartData(analytics.risk_levels) : [];
  const aiData = analytics ? toChartData(analytics.ai_generation) : [];

  const totalChanges = analytics?.total_changes ?? 0;
  const totalResolved = analytics?.review_status?.resolved ?? 0;
  const resolvePct = totalChanges > 0 ? Math.round((totalResolved / totalChanges) * 100) : 0;

  const stats = [
    { label: "Total Changes", value: isLoading ? "Loading..." : String(totalChanges), icon: FileDiff },
    { label: "Review Progress", value: isLoading ? "Loading..." : `${resolvePct}% resolved`, icon: CheckCircle2 },
    { label: "Compare Runs", value: isLoading ? "Loading..." : String(analytics?.total_compare_runs ?? 0), icon: BarChart3 },
    { label: "AI Accuracy", value: isLoading ? "Loading..." : analytics?.ai_accuracy_pct != null ? `${analytics.ai_accuracy_pct}%` : "N/A", icon: Target },
  ];

  return (
    <main className="max-w-[1200px] mx-auto px-8 py-8">
      {/* Breadcrumb + Header */}
      <div className="flex items-start justify-between mb-6">
        <div>
          <div className="flex items-center gap-2 mb-1">
            <Link to="/dashboard" className="text-[12px] font-semibold text-[#6B6B6B] no-underline hover:text-[#0A0A0A]" style={{ transition: "color 200ms" }}>Projects</Link>
            <span className="text-[12px] text-[#6B6B6B]">/</span>
            <Link to={projectPath} className="text-[12px] font-semibold text-[#6B6B6B] no-underline hover:text-[#0A0A0A]" style={{ transition: "color 200ms" }}>{project?.name ?? "Project"}</Link>
            <span className="text-[12px] text-[#6B6B6B]">/</span>
            <span className="text-[12px] font-semibold text-[#0A0A0A]">Analytics</span>
          </div>
          <h1 className="text-[22px] sm:text-[24px] font-semibold text-[#0A0A0A]" style={{ lineHeight: "1.25" }}>Project Analytics</h1>
          <p className="text-[14px] font-medium text-[#6B6B6B] mt-2" style={{ lineHeight: "1.43" }}>Review progress, AI metrics, and document-level insights.</p>
        </div>
        <Link to={projectPath} className="flex items-center gap-2 px-4 py-2 bg-white border border-[#E6E6E6] text-[#0A0A0A] no-underline font-semibold text-[14px] shrink-0 mt-2" style={{ borderRadius: "6px", transition: "background-color 150ms ease, border-color 150ms ease, color 150ms ease" }}>
          Back to Project
        </Link>
      </div>

      {error ? (
        <div className="mb-5 p-3.5 bg-white border border-[#C4242A] text-[14px] text-[#C4242A] font-semibold" style={{ borderRadius: "8px" }}>{error}</div>
      ) : null}

      {isLoading ? (
        <p className="text-[12px] text-[#6B6B6B]">Loading analytics...</p>
      ) : (
        <div className="flex flex-col gap-5">
          {/* KPI strip */}
          <KpiStrip className="!mb-0" items={stats.map((stat) => ({ label: stat.label, value: stat.value }))} />

          {/* Pie Charts */}
          <div className="grid grid-cols-4 gap-4">
            <div className="bg-white border border-[#E6E6E6] p-4" style={{ borderRadius: "12px", boxShadow: "none" }}>
              <h3 className="text-[14px] font-semibold text-[#0A0A0A] mb-2">Change Types</h3>
              <MiniPieChart data={changeTypeData} colors={CHANGE_TYPE_COLORS} title="By Type" icon={FileDiff} />
            </div>
            <div className="bg-white border border-[#E6E6E6] p-4" style={{ borderRadius: "12px", boxShadow: "none" }}>
              <h3 className="text-[14px] font-semibold text-[#0A0A0A] mb-2">Review Status</h3>
              <MiniPieChart data={reviewStatusData} colors={REVIEW_STATUS_COLORS} title="By Status" icon={CheckCircle2} />
            </div>
            <div className="bg-white border border-[#E6E6E6] p-4" style={{ borderRadius: "12px", boxShadow: "none" }}>
              <h3 className="text-[14px] font-semibold text-[#0A0A0A] mb-2">Risk Distribution</h3>
              <MiniPieChart data={riskData} colors={RISK_COLORS} title="AI Risk Levels" icon={ShieldAlert} />
            </div>
            <div className="bg-white border border-[#E6E6E6] p-4" style={{ borderRadius: "12px", boxShadow: "none" }}>
              <h3 className="text-[14px] font-semibold text-[#0A0A0A] mb-2">AI Generation</h3>
              <MiniPieChart data={aiData} colors={AI_COLORS} title="Draft Status" icon={Bot} />
            </div>
          </div>

          {/* AI Insights + Bar Chart */}
          <div className="grid grid-cols-[280px_1fr] gap-4">
            <section aria-labelledby="ai-insights-heading" className="flex flex-col gap-4">
              <h3 className="sr-only" id="ai-insights-heading">AI Insights</h3>
              <div className="bg-white border border-[#E6E6E6] p-5" style={{ borderRadius: "12px", boxShadow: "none" }}>
                <div className="flex items-center gap-1.5 mb-2">
                  <Target size={14} className="text-[#0A0A0A]" />
                  <span className="text-[12px] font-semibold text-[#6B6B6B] ">Accuracy</span>
                </div>
                <p className="text-[32px] font-semibold text-[#0A0A0A] leading-none tabular-nums">
                  {analytics?.ai_accuracy_pct != null ? `${analytics.ai_accuracy_pct}%` : "N/A"}
                </p>
                <p className="text-[12px] text-[#6B6B6B] mt-1.5">AI recommended status vs human decision</p>
              </div>
              <div className="bg-white border border-[#E6E6E6] p-5" style={{ borderRadius: "12px", boxShadow: "none" }}>
                <div className="flex items-center gap-1.5 mb-2">
                  <Bot size={14} className="text-[#3D3D3D]" />
                  <span className="text-[12px] font-semibold text-[#6B6B6B] ">Avg Confidence</span>
                </div>
                <p className="text-[32px] font-semibold text-[#0A0A0A] leading-none tabular-nums">
                  {analytics?.ai_avg_confidence != null ? `${Math.round(analytics.ai_avg_confidence * 100)}%` : "N/A"}
                </p>
                <p className="text-[12px] text-[#6B6B6B] mt-1.5">Average AI confidence score</p>
              </div>
            </section>
            <div className="bg-white border border-[#E6E6E6] p-5" style={{ borderRadius: "12px", boxShadow: "none" }}>
              <h3 className="text-[14px] font-semibold text-[#0A0A0A] mb-3">Per-Document Overview</h3>
              <DocumentBarChart data={analytics?.per_document ?? []} />
            </div>
          </div>

          {/* Document Table */}
          {analytics?.per_document?.length > 0 ? (
            <div className="bg-white border border-[#E6E6E6] p-5" style={{ borderRadius: "12px", boxShadow: "none" }}>
              <h3 className="text-[14px] font-semibold text-[#0A0A0A] mb-4">Document Breakdown</h3>
              <table className="w-full" style={{ borderCollapse: "collapse" }}>
                <thead>
                  <tr className="border-b border-[#E6E6E6]">
                    {["Document", "Compare runs", "Total changes", "Resolved", "Progress"].map((h, i) => (
                      <th className={`${i === 0 || i === 4 ? "text-left" : "text-right"} text-[12px] font-medium text-[#6B6B6B] py-2.5 px-3`} key={h}>{h}</th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {analytics.per_document.map((doc) => {
                    const pct = doc.total_changes > 0 ? Math.round((doc.resolved / doc.total_changes) * 100) : 0;
                    return (
                      <tr className="border-b border-[#F0F0F0]" key={doc.document_id} style={{ transition: "background 200ms" }} onMouseEnter={e => e.currentTarget.style.background = "#F8F8F8"} onMouseLeave={e => e.currentTarget.style.background = "transparent"}>
                        <td className="text-[14px] text-[#0A0A0A] py-2.5 px-3 font-medium">{doc.title}</td>
                        <td className="text-[14px] text-[#0A0A0A] py-2.5 px-3 tabular-nums text-right">{doc.compare_runs}</td>
                        <td className="text-[14px] text-[#0A0A0A] py-2.5 px-3 tabular-nums text-right">{doc.total_changes}</td>
                        <td className="text-[14px] text-[#0A0A0A] py-2.5 px-3 tabular-nums text-right">{doc.resolved}</td>
                        <td className="py-2.5 px-3">
                          <div className="flex items-center gap-2">
                            <div className="flex-1 h-1.5 bg-[#EEEEEE] overflow-hidden" style={{ borderRadius: "999px" }}>
                              <div className="h-full bg-[#1D5FBF]" style={{ width: `${pct}%`, borderRadius: "999px", transition: "width 300ms ease" }} />
                            </div>
                            <span className="text-[12px] font-semibold text-[#6B6B6B] tabular-nums w-8 text-right">{pct}%</span>
                          </div>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          ) : null}
        </div>
      )}
    </main>
  );
}
