export const CONSULTATION_LANGUAGES = [
  { code: "en-US", label: "English" },
  { code: "hi-IN", label: "Hindi (हिंदी)" },
  { code: "dv-MV", label: "Dhivehi (ދިވެހި)" },
];

export function getLanguageLabel(code: string) {
  return CONSULTATION_LANGUAGES.find((l) => l.code === code)?.label || code;
}
