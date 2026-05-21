interface IntakeReportViewProps {
  report: string;
  compact?: boolean;
}

/** Renders a markdown-lite clinical report (**Section:** text). */
export function IntakeReportView({ report, compact }: IntakeReportViewProps) {
  const lines = report.split("\n").filter((line, i, arr) => line.trim() || (i > 0 && arr[i - 1]?.trim()));

  return (
    <div className={`intake-report ${compact ? "intake-report-compact" : ""}`}>
      {lines.map((line, i) => {
        const trimmed = line.trim();
        if (!trimmed) return <div key={i} className="intake-report-spacer" />;
        if (trimmed.startsWith("# ")) {
          return (
            <h4 key={i} className="intake-report-title">
              {trimmed.slice(2)}
            </h4>
          );
        }
        const sectionMatch = trimmed.match(/^\*\*(.+?):\*\*\s*(.*)$/);
        if (sectionMatch) {
          return (
            <div key={i} className="intake-report-row">
              <span className="intake-report-label">{sectionMatch[1]}</span>
              <span className="intake-report-value">{sectionMatch[2] || "—"}</span>
            </div>
          );
        }
        if (trimmed.startsWith("- **")) {
          const bullet = trimmed.replace(/^- \*\*(.+?):\*\*\s*/, "");
          return (
            <p key={i} className="intake-report-bullet">
              {bullet}
            </p>
          );
        }
        return (
          <p key={i} className="intake-report-line">
            {trimmed}
          </p>
        );
      })}
    </div>
  );
}
