export type TriageRecord = {
  symptoms?: string[];
  result?: Record<string, unknown>;
  intakeData?: Record<string, unknown>;
  chatTranscript?: Array<{ role: string; content: string }>;
  createdAt?: string;
};

function joinList(value: unknown): string {
  if (Array.isArray(value)) return value.length ? value.join(", ") : "None reported";
  if (typeof value === "string" && value.trim()) return value.trim();
  return "None reported";
}

/** Build a readable report from structured intake when clinicalReport is missing (legacy rows). */
function reportFromIntake(triage: TriageRecord): string {
  const intake = triage.intakeData ?? {};
  const result = triage.result ?? {};
  const lines: string[] = ["# Patient intake report", ""];

  lines.push(`**Chief Complaint:** ${intake.chiefComplaint ?? triage.symptoms?.join(", ") ?? "—"}`);

  const hpi = [
    intake.duration,
    intake.severity ? `Severity: ${intake.severity}` : null,
    intake.character ? `Character: ${intake.character}` : null,
    (intake.associatedSymptoms as string[] | undefined)?.length
      ? `Associated: ${(intake.associatedSymptoms as string[]).join(", ")}`
      : null,
    intake.aggravatingFactors ? `Worse with: ${intake.aggravatingFactors}` : null,
    intake.relievingFactors ? `Better with: ${intake.relievingFactors}` : null,
  ]
    .filter(Boolean)
    .join(". ");
  lines.push(`**History of Presenting Illness:** ${hpi || "See intake conversation."}`);
  lines.push(`**Current Medications:** ${joinList(intake.currentMedications)}`);
  lines.push(`**Allergies:** ${joinList(intake.allergies)}`);
  lines.push(`**Past Medical History:** ${joinList(intake.medicalHistory)}`);
  lines.push(`**Family History:** ${joinList(intake.familyHistory)}`);
  lines.push(`**Red Flags Identified:** ${intake.redFlags ?? "None identified"}`);
  lines.push(
    `**Recommended Specialty:** ${result.recommendedSpecialty ?? intake.suggestedSpecialty ?? "General Practice"}`
  );
  lines.push(`**Triage Priority:** ${result.riskLevel ?? intake.riskLevel ?? "—"}`);
  if (result.riskScore != null) {
    lines.push(`**Risk score:** ${result.riskScore}/100`);
  }
  return lines.join("\n");
}

export function formatIntakeReport(triage: TriageRecord | null | undefined): string | null {
  if (!triage) return null;
  const report = triage.result?.clinicalReport;
  if (typeof report === "string" && report.trim()) return report.trim();
  if (triage.intakeData && Object.keys(triage.intakeData).length > 0) {
    return reportFromIntake(triage);
  }
  if (triage.symptoms?.length) {
    const result = triage.result ?? {};
    return [
      "# Patient intake report",
      "",
      `**Chief Complaint:** ${triage.symptoms.join(", ")}`,
      `**Recommended Specialty:** ${result.recommendedSpecialty ?? "General Practice"}`,
      `**Triage Priority:** ${result.riskLevel ?? "—"}`,
      result.recommendedAction ? `**Recommended action:** ${result.recommendedAction}` : "",
    ]
      .filter(Boolean)
      .join("\n");
  }
  return null;
}
