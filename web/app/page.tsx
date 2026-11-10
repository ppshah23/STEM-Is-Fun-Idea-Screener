"use client";

import Image from "next/image";
import { useEffect, useState, useSyncExternalStore } from "react";

// The project browser is addressable: #projects lists them, #projects/<id>
// opens one. Reading the hash as an external store keeps the URL the single
// source of truth, so nothing has to be copied into state and kept in step.
function subscribeToHash(onChange: () => void) {
  window.addEventListener("hashchange", onChange);
  return () => window.removeEventListener("hashchange", onChange);
}

function useHash(): string {
  return useSyncExternalStore(
    subscribeToHash,
    () => window.location.hash,
    () => "",
  );
}

function setHash(value: string) {
  if (value) {
    window.location.hash = value;
  } else {
    // Clearing with `hash = ""` leaves a bare "#" in the bar and fires nothing.
    history.replaceState(null, "", window.location.pathname + window.location.search);
    window.dispatchEvent(new HashChangeEvent("hashchange"));
  }
}

type CheckDimension =
  | "grade_level_fit"
  | "materials_feasibility"
  | "instructor_capability"
  | "ai_assistance_value"
  | "time_scope_fit"
  | "safety"
  | "pedagogical_alignment";

const CHECK_LABELS: Record<CheckDimension, string> = {
  grade_level_fit: "Grade-level fit",
  materials_feasibility: "Materials feasibility",
  instructor_capability: "Instructor capability",
  ai_assistance_value: "AI assistance value",
  time_scope_fit: "Time / scope fit",
  safety: "Safety",
  pedagogical_alignment: "Pedagogical alignment",
};

type SuggestedPart = { name: string; url: string; note: string };

type Assessment = {
  summary: string;
  verdict: "feasible" | "feasible_with_changes" | "needs_more_info" | "not_feasible";
  overall_score: number;
  safety_override: boolean;
  checks: Record<CheckDimension, { score: number; pass: boolean; notes: string; weight: number | null }>;
  blocking_issues: string[];
  open_questions: string[];
  suggested_changes: string[];
  suggested_parts: SuggestedPart[];
  mock: boolean;
};

type Message =
  | { role: "user"; content: string }
  | { role: "assistant"; status: "classifying" }
  | { role: "assistant"; status: "classified"; classification: LevelClassification }
  | { role: "assistant"; status: "review-prompt"; curriculumText: string }
  | { role: "assistant"; status: "thinking" }
  | { role: "assistant"; status: "error"; content: string }
  | { role: "assistant"; status: "done"; assessment: Assessment; level: Level }
  | { role: "assistant"; status: "review-done"; review: CurriculumReview };

type InterviewTurn = { role: "ai" | "prompter"; message: string };

// The intake questionnaire the teacher fills in before the screener. The bank
// is served by GET /api/questionnaire so these questions can't drift from the
// ones the pipeline reads answers from (pipeline/questionnaire.py).
type QuestionType = "text" | "one" | "many";

type IntakeQuestion = {
  id: string;
  section: string;
  type: QuestionType;
  question: string;
  help?: string;
  placeholder?: string;
  options?: string[];
};

type IntakeSection = { key: string; name: string };

type QuestionBank = { sections: IntakeSection[]; questions: IntakeQuestion[] };

// Chip answers are a list, free-text answers a string -- matches the shape
// pipeline/questionnaire.py normalizes.
type IntakeAnswers = Record<string, string | string[]>;

type RoadmapDay = {
  day: number;
  title: string;
  summary: string;
  key_activities: string[];
  materials: string[];
};

type Roadmap = {
  title: string;
  total_sessions: number;
  session_length_minutes: number;
  duration_summary: string;
  days: RoadmapDay[];
  open_questions: string[];
  shopping_list: SuggestedPart[];
};

const VERDICT_STYLE: Record<Assessment["verdict"], string> = {
  feasible: "bg-emerald-400/10 text-emerald-700 border-emerald-400/30",
  feasible_with_changes: "bg-amber-400/10 text-amber-700 border-amber-400/30",
  needs_more_info: "bg-sky-400/10 text-sky-700 border-sky-400/30",
  not_feasible: "bg-red-400/10 text-red-700 border-red-400/30",
};

const VERDICT_LABEL: Record<Assessment["verdict"], string> = {
  feasible: "Feasible",
  feasible_with_changes: "Feasible with changes",
  needs_more_info: "Needs more info",
  not_feasible: "Not feasible",
};

type Level = "level_1" | "level_2" | "level_3";

type LevelSignalDimension =
  | "existing_artifact"
  | "relevant_experience"
  | "goal_clarity"
  | "decision_ownership"
  | "guidance_request";

type PughCriterion = { score: number; relative: -1 | 0 | 1; weight: number; weighted: number };
type PughCandidate = { criteria: Record<string, PughCriterion>; net_score: number };

type LevelClassification = {
  summary: string;
  level: Level;
  level_label: string;
  existing_artifact_override: boolean;
  matrix: { level_2: PughCandidate; level_3: PughCandidate };
  signals: Record<LevelSignalDimension, { score: number; notes: string }>;
  mock: boolean;
};

type ReviewItem = { item: string; reason: string };

type RestructuredSlideLayout =
  | "TITLE_AND_BODY"
  | "Statement"
  | "Section"
  | "Frame Only"
  | "Title Only"
  | "Agenda Numbered"
  | "Title & Bullets";

type RestructuredSlideType =
  | "title"
  | "hook"
  | "review_question"
  | "concept"
  | "challenge"
  | "activity_bridge"
  | "section_break"
  | "recap";

type RestructuredSlide = {
  order: number;
  layout: RestructuredSlideLayout;
  type: RestructuredSlideType;
  title: string;
  content: string;
  speaker_notes: string;
  source_reference: string;
};

type RestructuredDay = {
  day: number;
  title: string;
  slides: RestructuredSlide[];
};

type CurriculumReview = {
  summary: string;
  strengths: string[];
  cut_candidates: ReviewItem[];
  add_candidates: ReviewItem[];
  adjust_candidates: ReviewItem[];
  open_questions: string[];
  restructured_outline: RestructuredDay[];
};

const SLIDE_LAYOUT_STYLE: Record<RestructuredSlideLayout, string> = {
  TITLE_AND_BODY: "bg-indigo-400/10 text-indigo-700 border-indigo-400/30",
  Statement: "bg-sky-400/10 text-sky-700 border-sky-400/30",
  Section: "bg-amber-400/10 text-amber-700 border-amber-400/30",
  "Frame Only": "bg-white/65 text-[#2B2419]/65 border-[#6E5E42]/30",
  "Title Only": "bg-white/65 text-[#2B2419]/65 border-[#6E5E42]/30",
  "Agenda Numbered": "bg-emerald-400/10 text-emerald-700 border-emerald-400/30",
  "Title & Bullets": "bg-white/65 text-[#2B2419]/65 border-[#6E5E42]/30",
};

const LEVEL_LABEL: Record<Level, string> = {
  level_1: "Guided",
  level_2: "Driven",
  level_3: "Review",
};

const LEVEL_STYLE: Record<Level, string> = {
  level_1: "bg-cyan-400/10 text-cyan-700 border-cyan-400/30",
  level_2: "bg-violet-400/10 text-violet-700 border-violet-400/30",
  level_3: "bg-pink-400/10 text-pink-700 border-pink-400/30",
};

const SIGNAL_LABEL: Record<LevelSignalDimension, string> = {
  existing_artifact: "Existing artifact",
  relevant_experience: "Relevant experience",
  goal_clarity: "Goal clarity",
  decision_ownership: "Decision ownership",
  guidance_request: "Guidance request",
};

function LevelBadge({ level }: { level: Level }) {
  return (
    <span
      className={`inline-flex items-center gap-1.5 rounded-full border px-3 py-1 text-xs font-medium ${LEVEL_STYLE[level]}`}
    >
      <span className="h-1.5 w-1.5 rounded-full bg-current" />
      {LEVEL_LABEL[level]}
    </span>
  );
}

const API_BASE = process.env.NEXT_PUBLIC_API_BASE ?? "";

function scoreColor(score: number): string {
  if (score >= 70) return "text-emerald-600";
  if (score >= 40) return "text-amber-600";
  return "text-red-600";
}

function scoreBarColor(score: number): string {
  if (score >= 70) return "bg-emerald-500";
  if (score >= 40) return "bg-amber-500";
  return "bg-red-500";
}

function ChevronIcon({ className }: { className?: string }) {
  return (
    <svg viewBox="0 0 20 20" fill="none" className={className} aria-hidden="true">
      <path d="M5 7.5L10 12.5L15 7.5" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}

function WarningIcon({ className }: { className?: string }) {
  return (
    <svg viewBox="0 0 20 20" fill="none" className={className} aria-hidden="true">
      <path
        d="M8.68 3.5a1.5 1.5 0 0 1 2.64 0l6.32 11.4A1.5 1.5 0 0 1 16.32 17H3.68a1.5 1.5 0 0 1-1.32-2.1L8.68 3.5Z"
        stroke="currentColor"
        strokeWidth="1.4"
        strokeLinejoin="round"
      />
      <path d="M10 8v3.5" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" />
      <circle cx="10" cy="13.6" r="0.9" fill="currentColor" />
    </svg>
  );
}

function SendIcon({ className }: { className?: string }) {
  return (
    <svg viewBox="0 0 20 20" fill="none" className={className} aria-hidden="true">
      <path d="M10 15.5V4.5" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" />
      <path d="M5 9.5L10 4.5L15 9.5" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}

function CartIcon({ className }: { className?: string }) {
  return (
    <svg viewBox="0 0 20 20" fill="none" className={className} aria-hidden="true">
      <path
        d="M3 3h1.5l1.6 8.6a1.5 1.5 0 0 0 1.48 1.23h6.1a1.5 1.5 0 0 0 1.47-1.19L16.5 6.5H5.1"
        stroke="currentColor"
        strokeWidth="1.4"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
      <circle cx="8" cy="16.5" r="1.15" fill="currentColor" />
      <circle cx="14" cy="16.5" r="1.15" fill="currentColor" />
    </svg>
  );
}

function ExternalLinkIcon({ className }: { className?: string }) {
  return (
    <svg viewBox="0 0 20 20" fill="none" className={className} aria-hidden="true">
      <path d="M8.5 5H5.5a1 1 0 0 0-1 1v8.5a1 1 0 0 0 1 1H14a1 1 0 0 0 1-1v-3" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" strokeLinejoin="round" />
      <path d="M11.5 3.5H16v4.5" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" strokeLinejoin="round" />
      <path d="M16 3.5L9.5 10" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}

function CloseIcon({ className }: { className?: string }) {
  return (
    <svg viewBox="0 0 20 20" fill="none" className={className} aria-hidden="true">
      <path d="M5 5l10 10M15 5L5 15" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" />
    </svg>
  );
}

function AssessmentCard({
  assessment,
  level,
  onShowParts,
}: {
  assessment: Assessment;
  level?: Level;
  onShowParts: (parts: SuggestedPart[]) => void;
}) {
  return (
    <div className="space-y-5">
      {assessment.mock && (
        <div className="rounded-xl border border-purple-400/30 bg-purple-400/10 px-3 py-2 text-xs font-medium text-purple-800">
          MOCK MODE — this is randomized placeholder data. No API call was
          made and nothing here reflects a real screening.
        </div>
      )}

      <div className="flex flex-wrap items-center gap-3">
        <span
          className={`inline-flex items-center gap-1.5 rounded-full border px-3 py-1 text-xs font-medium ${VERDICT_STYLE[assessment.verdict]}`}
        >
          <span className="h-1.5 w-1.5 rounded-full bg-current" />
          {VERDICT_LABEL[assessment.verdict]}
        </span>
        {level && <LevelBadge level={level} />}
        <span className={`text-2xl font-bold tabular-nums ${scoreColor(assessment.overall_score)}`}>
          {assessment.overall_score}
          <span className="text-sm font-medium text-[#2B2419]/50">/100</span>
        </span>
        {(assessment.suggested_parts ?? []).length > 0 && (
          <button
            type="button"
            onClick={() => onShowParts(assessment.suggested_parts)}
            className="ml-auto inline-flex items-center gap-1.5 rounded-full border border-amber-400/30 bg-amber-400/10 px-3 py-1 text-xs font-medium text-amber-700 transition-colors hover:bg-amber-400/20"
          >
            <CartIcon className="h-3.5 w-3.5" />
            Suggested parts ({assessment.suggested_parts.length})
          </button>
        )}
      </div>

      {assessment.safety_override && (
        <p className="flex items-start gap-2 rounded-lg border border-red-400/30 bg-red-400/10 px-3 py-2 text-sm font-medium text-red-700">
          <WarningIcon className="mt-0.5 h-4 w-4 shrink-0" />
          Safety scored too low — this overrides every other dimension, regardless of score.
        </p>
      )}

      <p className="text-[15px] leading-relaxed text-[#2B2419]/90">{assessment.summary}</p>

      {assessment.blocking_issues.length > 0 && (
        <Section title="Blocking issues" accent="border-red-400/50">
          <ul className="list-disc space-y-1 pl-5 text-red-700/90">
            {assessment.blocking_issues.map((issue, i) => (
              <li key={i}>{issue}</li>
            ))}
          </ul>
        </Section>
      )}

      {assessment.open_questions.length > 0 && (
        <Section title="Open questions" accent="border-sky-400/50">
          <ul className="list-disc space-y-1 pl-5 text-[#2B2419]/80">
            {assessment.open_questions.map((q, i) => (
              <li key={i}>{q}</li>
            ))}
          </ul>
        </Section>
      )}

      {assessment.suggested_changes.length > 0 && (
        <Section title="Suggested changes" accent="border-emerald-400/50">
          <ul className="list-disc space-y-1 pl-5 text-[#2B2419]/80">
            {assessment.suggested_changes.map((c, i) => (
              <li key={i}>{c}</li>
            ))}
          </ul>
        </Section>
      )}

      <details className="group rounded-xl border border-[#6E5E42]/20 bg-white/40 p-3.5 open:bg-white/55">
        <summary className="flex cursor-pointer list-none items-center justify-between text-sm font-medium text-[#2B2419]/80 marker:content-none [&::-webkit-details-marker]:hidden">
          Full rubric breakdown (weighted decision matrix)
          <ChevronIcon className="h-4 w-4 shrink-0 text-[#2B2419]/50 transition-transform duration-200 group-open:rotate-180" />
        </summary>
        <div className="mt-4 space-y-4 border-t border-[#6E5E42]/20 pt-4">
          {(Object.keys(CHECK_LABELS) as CheckDimension[]).map((dim) => {
            const check = assessment.checks[dim];
            return (
              <div key={dim} className="text-sm">
                <div className="flex items-center justify-between font-medium text-[#2B2419]/80">
                  <span>
                    {CHECK_LABELS[dim]}
                    {check.weight !== null && (
                      <span className="ml-2 text-xs font-normal text-[#2B2419]/45">
                        {check.weight}% weight
                      </span>
                    )}
                    {check.weight === null && (
                      <span className="ml-2 text-xs font-normal text-[#2B2419]/45">
                        hard gate
                      </span>
                    )}
                  </span>
                  <span className={`font-semibold tabular-nums ${scoreColor(check.score)}`}>
                    {check.score}
                  </span>
                </div>
                <div className="mt-1.5 h-1.5 w-full overflow-hidden rounded-full bg-white/65">
                  <div
                    className={`h-full rounded-full transition-all duration-500 ${scoreBarColor(check.score)}`}
                    style={{ width: `${check.score}%` }}
                  />
                </div>
                <p className="mt-1.5 text-xs leading-relaxed text-[#2B2419]/55">{check.notes}</p>
              </div>
            );
          })}
        </div>
      </details>
    </div>
  );
}

function Section({ title, accent, children }: { title: string; accent: string; children: React.ReactNode }) {
  return (
    <div className={`border-l-2 ${accent} pl-3`}>
      <h3 className="text-xs font-semibold uppercase tracking-wider text-[#2B2419]/55">
        {title}
      </h3>
      <div className="mt-1.5 text-sm">{children}</div>
    </div>
  );
}

function ClassificationCard({ classification }: { classification: LevelClassification }) {
  const { level, summary, matrix, mock } = classification;
  return (
    <div className="space-y-4">
      {mock && (
        <div className="rounded-xl border border-purple-400/30 bg-purple-400/10 px-3 py-2 text-xs font-medium text-purple-800">
          MOCK MODE — this is randomized placeholder data. No API call was
          made and nothing here reflects a real classification.
        </div>
      )}
      <div className="flex flex-wrap items-center gap-3">
        <LevelBadge level={level} />
      </div>
      <p className="text-[15px] leading-relaxed text-[#2B2419]/90">{summary}</p>
      <details className="group rounded-xl border border-[#6E5E42]/20 bg-white/40 p-3.5 open:bg-white/55">
        <summary className="flex cursor-pointer list-none items-center justify-between text-sm font-medium text-[#2B2419]/80 marker:content-none [&::-webkit-details-marker]:hidden">
          Pugh matrix (how this was decided)
          <ChevronIcon className="h-4 w-4 shrink-0 text-[#2B2419]/50 transition-transform duration-200 group-open:rotate-180" />
        </summary>
        <div className="mt-4 space-y-5 border-t border-[#6E5E42]/20 pt-4">
          {(["level_2", "level_3"] as const).map((candidate) => (
            <div key={candidate} className="text-sm">
              <div className="flex items-center justify-between font-medium text-[#2B2419]/80">
                <span>{LEVEL_LABEL[candidate]} vs. Guided (datum)</span>
                <span
                  className={`font-semibold tabular-nums ${
                    matrix[candidate].net_score > 0 ? "text-emerald-600" : "text-[#2B2419]/50"
                  }`}
                >
                  net {matrix[candidate].net_score > 0 ? "+" : ""}
                  {matrix[candidate].net_score}
                </span>
              </div>
              <div className="mt-2 space-y-1">
                {Object.entries(matrix[candidate].criteria).map(([dim, c]) => (
                  <div key={dim} className="flex items-center justify-between text-xs text-[#2B2419]/65">
                    <span>{SIGNAL_LABEL[dim as LevelSignalDimension]}</span>
                    <span className="flex items-center gap-2 tabular-nums">
                      <span>{c.score}</span>
                      <span
                        className={
                          c.relative > 0 ? "text-emerald-600" : c.relative < 0 ? "text-red-600" : "text-[#2B2419]/40"
                        }
                      >
                        {c.relative > 0 ? "▲" : c.relative < 0 ? "▼" : "–"}
                      </span>
                      <span className="text-[#2B2419]/40">×{c.weight}</span>
                    </span>
                  </div>
                ))}
              </div>
            </div>
          ))}
        </div>
      </details>
    </div>
  );
}

function ReviewItemList({ items }: { items: ReviewItem[] }) {
  return (
    <ul className="space-y-2">
      {items.map((entry, i) => (
        <li key={i} className="text-[#2B2419]/80">
          <span className="font-medium text-[#2B2419]/90">{entry.item}</span> — {entry.reason}
        </li>
      ))}
    </ul>
  );
}

function RestructuredOutlineView({ days }: { days: RestructuredDay[] }) {
  if (days.length === 0) return null;
  return (
    <Section title="Restructured into the house format" accent="border-indigo-400/50">
      <p className="mb-3 text-xs text-[#2B2419]/55">
        Same content, reorganized onto the STEM is FUN day-arc and slide-layout skeleton — every
        slide traces back to something already in the original submission.
      </p>
      <div className="space-y-3">
        {days.map((day) => (
          <details
            key={day.day}
            className="group rounded-xl border border-[#6E5E42]/20 bg-white/40 p-3.5 open:bg-white/55"
          >
            <summary className="flex cursor-pointer list-none items-center justify-between text-sm font-medium text-[#2B2419]/80 marker:content-none [&::-webkit-details-marker]:hidden">
              <span className="flex items-center gap-2">
                <span className="flex h-6 w-6 shrink-0 items-center justify-center rounded-full bg-gradient-to-br from-indigo-400 to-sky-500 text-xs font-bold text-[#2B2419]">
                  {day.day}
                </span>
                {day.title}
              </span>
              <span className="flex items-center gap-2 text-xs font-normal text-[#2B2419]/50">
                {day.slides.length} slides
                <ChevronIcon className="h-4 w-4 shrink-0 transition-transform duration-200 group-open:rotate-180" />
              </span>
            </summary>
            <div className="mt-3 space-y-2 border-t border-[#6E5E42]/20 pt-3">
              {day.slides.map((slide) => (
                <div
                  key={slide.order}
                  className="rounded-lg border border-[#6E5E42]/20 bg-white/35 p-3 text-sm"
                >
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="text-xs font-semibold text-[#2B2419]/50">#{slide.order}</span>
                    <span
                      className={`rounded-full border px-2 py-0.5 text-[11px] font-medium ${SLIDE_LAYOUT_STYLE[slide.layout]}`}
                    >
                      {slide.layout}
                    </span>
                    <span className="text-[11px] uppercase tracking-wider text-[#2B2419]/40">
                      {slide.type.replace("_", " ")}
                    </span>
                  </div>
                  <p className="mt-1.5 font-medium text-[#2B2419]/90">{slide.title}</p>
                  <p className="mt-1 whitespace-pre-wrap text-[#2B2419]/70">{slide.content}</p>
                  {slide.speaker_notes && (
                    <p className="mt-1.5 text-xs italic text-[#2B2419]/50">{slide.speaker_notes}</p>
                  )}
                  <p className="mt-1.5 text-[11px] text-[#2B2419]/45">
                    Source: {slide.source_reference}
                  </p>
                </div>
              ))}
            </div>
          </details>
        ))}
      </div>
    </Section>
  );
}

function ReviewCard({ review }: { review: CurriculumReview }) {
  return (
    <div className="space-y-5">
      <p className="flex items-start gap-2 rounded-lg border border-sky-400/30 bg-sky-400/10 px-3 py-2 text-sm font-medium text-sky-700">
        These are observations, not a rewrite — you decide what to act on.
      </p>
      <p className="text-[15px] leading-relaxed text-[#2B2419]/90">{review.summary}</p>
      {review.strengths.length > 0 && (
        <Section title="Strengths" accent="border-emerald-400/50">
          <ul className="list-disc space-y-1 pl-5 text-[#2B2419]/80">
            {review.strengths.map((s, i) => (
              <li key={i}>{s}</li>
            ))}
          </ul>
        </Section>
      )}
      {review.cut_candidates.length > 0 && (
        <Section title="Consider cutting" accent="border-red-400/50">
          <ReviewItemList items={review.cut_candidates} />
        </Section>
      )}
      {review.add_candidates.length > 0 && (
        <Section title="Consider adding" accent="border-emerald-400/50">
          <ReviewItemList items={review.add_candidates} />
        </Section>
      )}
      {review.adjust_candidates.length > 0 && (
        <Section title="Consider adjusting" accent="border-amber-400/50">
          <ReviewItemList items={review.adjust_candidates} />
        </Section>
      )}
      {review.open_questions.length > 0 && (
        <Section title="Open questions" accent="border-sky-400/50">
          <ul className="list-disc space-y-1 pl-5 text-[#2B2419]/80">
            {review.open_questions.map((q, i) => (
              <li key={i}>{q}</li>
            ))}
          </ul>
        </Section>
      )}
      <RestructuredOutlineView days={review.restructured_outline} />
    </div>
  );
}

function ReviewPromptForm({
  busy,
  onSubmit,
}: {
  busy: boolean;
  onSubmit: (constraints: string) => void;
}) {
  const [constraints, setConstraints] = useState("");
  return (
    <div className="space-y-3">
      <p className="text-sm text-[#2B2419]/70">
        This looks like an already-completed project or curriculum. Any constraints for the
        review? (time limit, different age group, materials change — optional)
      </p>
      <div className="flex items-center gap-2">
        <input
          value={constraints}
          onChange={(e) => setConstraints(e.target.value)}
          placeholder="e.g. need to cut to 3 sessions"
          className="flex-1 rounded-full border border-[#6E5E42]/20 bg-white/45 px-4 py-2 text-sm text-[#2B2419] placeholder:text-[#2B2419]/45 outline-none focus:border-[#6E5E42]/40"
          disabled={busy}
        />
        <button
          type="button"
          onClick={() => onSubmit(constraints.trim())}
          disabled={busy}
          className="shrink-0 rounded-full bg-gradient-to-br from-sky-400 to-indigo-500 px-4 py-2 text-sm font-medium text-white shadow-md shadow-sky-500/20 transition-transform enabled:hover:scale-105 disabled:opacity-30"
        >
          Get feedback
        </button>
      </div>
    </div>
  );
}

function RoadmapView({
  roadmap,
  level,
  onShowParts,
}: {
  roadmap: Roadmap;
  level?: Level;
  onShowParts: (parts: SuggestedPart[]) => void;
}) {
  return (
    <div className="space-y-5">
      <div>
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div className="flex items-center gap-2">
            <h3 className="text-lg font-semibold text-[#2B2419]">{roadmap.title}</h3>
            {level && <LevelBadge level={level} />}
          </div>
          {(roadmap.shopping_list ?? []).length > 0 && (
            <button
              type="button"
              onClick={() => onShowParts(roadmap.shopping_list)}
              className="inline-flex items-center gap-1.5 rounded-full border border-amber-400/30 bg-amber-400/10 px-3 py-1 text-xs font-medium text-amber-700 transition-colors hover:bg-amber-400/20"
            >
              <CartIcon className="h-3.5 w-3.5" />
              Shopping list ({roadmap.shopping_list.length})
            </button>
          )}
        </div>
        <p className="mt-1 text-sm text-[#2B2419]/65">
          <span className="font-medium text-[#2B2419]/80">
            {roadmap.total_sessions} sessions x {roadmap.session_length_minutes} min
          </span>{" "}
          — {roadmap.duration_summary}
        </p>
      </div>

      <div className="space-y-3">
        {roadmap.days.map((day) => (
          <div key={day.day} className="rounded-xl border border-[#6E5E42]/20 bg-white/40 p-4">
            <div className="flex items-center gap-2">
              <span className="flex h-6 w-6 shrink-0 items-center justify-center rounded-full bg-gradient-to-br from-sky-400 to-indigo-500 text-xs font-bold text-[#2B2419]">
                {day.day}
              </span>
              <p className="text-sm font-medium text-[#2B2419]">{day.title}</p>
            </div>
            <p className="mt-2 text-sm text-[#2B2419]/70">{day.summary}</p>
            {day.key_activities.length > 0 && (
              <div className="mt-2">
                <p className="text-xs font-semibold uppercase tracking-wider text-[#2B2419]/50">Activities</p>
                <ul className="mt-1 list-disc space-y-0.5 pl-5 text-sm text-[#2B2419]/70">
                  {day.key_activities.map((a, i) => (
                    <li key={i}>{a}</li>
                  ))}
                </ul>
              </div>
            )}
            {day.materials.length > 0 && (
              <div className="mt-2">
                <p className="text-xs font-semibold uppercase tracking-wider text-[#2B2419]/50">Materials</p>
                <ul className="mt-1 list-disc space-y-0.5 pl-5 text-sm text-[#2B2419]/70">
                  {day.materials.map((m, i) => (
                    <li key={i}>{m}</li>
                  ))}
                </ul>
              </div>
            )}
          </div>
        ))}
      </div>

      {roadmap.open_questions.length > 0 && (
        <Section title="Open questions" accent="border-sky-400/50">
          <ul className="list-disc space-y-1 pl-5 text-[#2B2419]/80">
            {roadmap.open_questions.map((q, i) => (
              <li key={i}>{q}</li>
            ))}
          </ul>
        </Section>
      )}
    </div>
  );
}

function QuestionnaireStage({
  bank,
  answers,
  setAnswers,
  onFinish,
  onSkipAll,
}: {
  bank: QuestionBank;
  answers: IntakeAnswers;
  setAnswers: React.Dispatch<React.SetStateAction<IntakeAnswers>>;
  onFinish: () => void;
  onSkipAll: () => void;
}) {
  const [at, setAt] = useState(0);
  const questions = bank.questions;
  const q = questions[at];
  const sectionName = bank.sections.find((s) => s.key === q.section)?.name ?? q.section;
  const isLast = at === questions.length - 1;

  const picked = Array.isArray(answers[q.id]) ? (answers[q.id] as string[]) : [];
  const typed = typeof answers[q.id] === "string" ? (answers[q.id] as string) : "";
  const noteKey = `${q.id}__note`;
  const note = typeof answers[noteKey] === "string" ? (answers[noteKey] as string) : "";

  // The idea itself is the one answer the screener can't run without.
  const ideaMissing = q.id === "idea_text" && !typed.trim();

  function toggle(option: string) {
    setAnswers((prev) => {
      const current = Array.isArray(prev[q.id]) ? (prev[q.id] as string[]) : [];
      if (q.type === "one") {
        return { ...prev, [q.id]: current.includes(option) ? [] : [option] };
      }
      return {
        ...prev,
        [q.id]: current.includes(option)
          ? current.filter((o) => o !== option)
          : [...current, option],
      };
    });
  }

  function advance(step: number) {
    const next = at + step;
    if (next < 0) return;
    if (next >= questions.length) {
      onFinish();
      return;
    }
    setAt(next);
  }

  function skip() {
    setAnswers((prev) => ({ ...prev, [q.id]: q.type === "text" ? "" : [] }));
    if (isLast) onFinish();
    else setAt(at + 1);
  }

  const answeredCount = questions.filter((item) => {
    const a = answers[item.id];
    return Array.isArray(a) ? a.length > 0 : typeof a === "string" && a.trim().length > 0;
  }).length;

  return (
    <div className="flex flex-1 flex-col">
      <div className="mb-4">
        <div className="mb-2 flex items-baseline justify-between text-xs">
          <span className="font-medium uppercase tracking-wider text-sky-700">{sectionName}</span>
          <span className="tabular-nums text-[#2B2419]/50">
            {at + 1} of {questions.length}
          </span>
        </div>
        <div className="h-1 overflow-hidden rounded-full bg-white/65">
          <div
            className="h-full rounded-full bg-gradient-to-r from-sky-400 to-indigo-500 transition-all duration-300"
            style={{ width: `${(answeredCount / questions.length) * 100}%` }}
          />
        </div>
      </div>

      <div
        key={q.id}
        className="animate-fade-in rounded-2xl border border-[#6E5E42]/20 bg-white/50 px-5 py-5 shadow-xl shadow-[#5A4A2E]/10 backdrop-blur-sm"
      >
        <h2 className="text-lg font-semibold leading-snug text-[#2B2419]">{q.question}</h2>
        {q.help && <p className="mt-2 text-sm leading-relaxed text-[#2B2419]/55">{q.help}</p>}

        {q.type !== "text" && q.options && (
          <>
            <div className="mt-4 flex flex-wrap gap-2">
              {q.options.map((option) => {
                const on = picked.includes(option);
                return (
                  <button
                    key={option}
                    type="button"
                    role={q.type === "one" ? "radio" : "checkbox"}
                    aria-checked={on}
                    onClick={() => toggle(option)}
                    className={`rounded-full border px-4 py-2 text-sm transition-colors ${
                      on
                        ? "border-sky-500 bg-sky-400/35 font-medium text-[#2B2419]"
                        : "border-[#6E5E42]/25 text-[#2B2419]/70 hover:border-[#6E5E42]/50 hover:text-[#2B2419]"
                    }`}
                  >
                    {option}
                  </button>
                );
              })}
            </div>
            <p className="mt-3 text-xs text-[#2B2419]/45">
              {q.type === "one"
                ? "Pick the closest one, or add anything else below."
                : "Pick as many as apply, or none. Add anything else below."}
            </p>
          </>
        )}

        <textarea
          id={`intake-${q.id}`}
          value={q.type === "text" ? typed : note}
          onChange={(e) =>
            setAnswers((prev) => ({
              ...prev,
              [q.type === "text" ? q.id : noteKey]: e.target.value,
            }))
          }
          placeholder={
            q.type === "text" ? q.placeholder ?? "Your answer…" : "Anything else about this? (optional)"
          }
          rows={q.type === "text" ? 4 : 2}
          className="mt-4 w-full resize-y rounded-xl border border-[#6E5E42]/20 bg-white/40 px-3.5 py-2.5 text-sm text-[#2B2419] placeholder:text-[#2B2419]/40 outline-none transition-colors focus:border-[#6E5E42]/45"
        />

        <div className="mt-4 flex flex-wrap items-center gap-2 border-t border-[#6E5E42]/20 pt-4">
          <button
            type="button"
            onClick={() => advance(-1)}
            disabled={at === 0}
            className="rounded-full border border-[#6E5E42]/25 px-4 py-2 text-sm text-[#2B2419]/70 transition-colors enabled:hover:border-[#6E5E42]/50 enabled:hover:text-[#2B2419] disabled:opacity-25"
          >
            Back
          </button>
          <button
            type="button"
            onClick={skip}
            className="rounded-full px-3 py-2 text-sm text-[#2B2419]/50 underline decoration-[#6E5E42]/40 underline-offset-4 transition-colors hover:text-[#2B2419]/70"
          >
            I&rsquo;m not sure yet
          </button>
          <div className="ml-auto flex items-center gap-2">
            <button
              type="button"
              onClick={() => advance(1)}
              disabled={ideaMissing}
              title={ideaMissing ? "The screener needs your idea to start from." : undefined}
              className="rounded-full bg-gradient-to-br from-sky-400 to-indigo-500 px-5 py-2 text-sm font-medium text-white shadow-md shadow-sky-500/20 transition-transform enabled:hover:scale-105 disabled:opacity-30"
            >
              {isLast ? "Finish" : "Next"}
            </button>
          </div>
        </div>
      </div>

      <div className="mt-4 text-center">
        <button
          type="button"
          onClick={onSkipAll}
          disabled={!String(answers["idea_text"] ?? "").trim()}
          className="text-xs text-[#2B2419]/45 underline decoration-[#6E5E42]/35 underline-offset-4 transition-colors enabled:hover:text-[#2B2419]/65 disabled:opacity-40"
        >
          Skip the rest and screen my idea now
        </button>
      </div>
    </div>
  );
}

// The five Curriculum Architect stages, in the fixed order the engine runs
// them. Gates and labels mirror curriculum_developer_tool_v2's skill.yaml
// files; Sp is left out because it is instructor-scope, not per project.
const ARCHITECT_STAGES: { id: string; label: string; gate: string; note: string }[] = [
  { id: "S0", label: "intake", gate: "soft", note: "seeded on create" },
  { id: "S1", label: "domain plan", gate: "hard", note: "not started" },
  { id: "S2", label: "lesson architecture", gate: "hard", note: "not started" },
  { id: "S3", label: "lesson content", gate: "hard", note: "once per lesson" },
  { id: "S4", label: "slide outline", gate: "soft", note: "once per lesson" },
];

// Where the owner's pipeline forks after the lesson architecture, and neither
// branch has an implementation here. Derived from the skill table in
// CURRICULUM_SKILLS_QUICK_REFERENCE.md: 4.1 takes "the exact Skill 4
// review/audit revision", which is our S2, so the pre-POC branch hangs off S2
// rather than off the end. See docs/ARCHITECTURE_FINDINGS.md §3.11.
const FORKS: { x: number; caption: string; note: string; nodes: [string, string][] }[] = [
  {
    x: 16,
    caption: "Pre-POC path — not built here",
    note: "Planning and parts. None of it buys anything.",
    nodes: [
      ["4.1 Feasibility review", "time, prep, resources, instructor attention"],
      ["Instructor decision", "the teaching-approach call, recorded"],
      ["4.2 A BOM recommendation", "sourced parts and prices — not an approved BOM"],
      ["4.3 Prototype plan", "a bounded reference build, reconciled with 4.2"],
      ["4.2 B Shopping list", "versioned BOM, only after explicit acceptance"],
    ],
  },
  {
    x: 394,
    caption: "Deck path — not built here",
    note: "Continues from the slide outline.",
    nodes: [
      ["7 Slide author", "slide text, media and notes specification"],
      ["8 Slide builder", "how the deck gets assembled"],
      ["9 PowerPoint builder", "renders it — export.pptx is a stub"],
    ],
  },
];

const INK = "#2B2419";
const QUIET = "#6E5E42";
const GOOD = "#059669";
const NEXT = "#0284C7";
const SOON = "#B45309";

// Where this idea sits once the roadmap exists: the Idea Screener half is
// finished, the Architect half has not begun, because a roadmap is not yet a
// project. Mirrors docs/diagrams/handoff-flow.svg in the app's own palette.
type ArchitectStage = {
  id: string;
  label: string;
  state: "done" | "partial" | "todo";
  headline: string;
  gate: string;
  version: string;
  active: boolean;
};

type ProjectStatus = {
  id: string;
  note: string;
  runs: number;
  next_stage: string;
  next_lesson: string;
  next_gate: string;
  stages: ArchitectStage[];
  blocked?: string | null;
};

// A freshly screened idea has no project yet, so nothing on the Architect
// track has run and S1 is what a project would reach first.
const FRESH_TRACK: ArchitectStage[] = ARCHITECT_STAGES.map((s) => ({
  id: s.id,
  label: s.label,
  gate: s.gate,
  version: "0.1.0",
  state: "todo" as const,
  headline: s.note,
  active: s.id === "S1",
}));

function HandoffStage({
  screener,
  track,
  nextStage,
  nextLesson,
  heading,
  intro,
  callout,
  onBack,
  backLabel,
  onStartOver,
  startOverLabel,
}: {
  screener: {
    level: Level | null;
    verdict: Assessment["verdict"] | null;
    intake: boolean;
  } | null;
  track: ArchitectStage[];
  nextStage: string;
  nextLesson: string;
  heading: string;
  intro: string;
  callout: React.ReactNode;
  onBack: () => void;
  backLabel: string;
  onStartOver: () => void;
  startOverLabel: string;
}) {
  const cardX = [16, 265, 514];
  const colX = [16, 165, 314, 463, 612];
  const cardW = 229;
  const colW = 129;
  // The two "done" bands only describe an idea that came through the screener.
  // A project created straight in the engine has no questionnaire or screening
  // record, so the drawing starts at the Architect track and shifts up.
  const aY = screener ? 280 : 8;
  const nY = aY + 198;
  const height = aY + 600;
  const level = screener?.level ?? null;
  const verdict = screener?.verdict ?? null;
  const tick = (x: number, y: number) => (
    <path
      d={`M${x} ${y}l3.5 3.5l6 -7`}
      fill="none"
      stroke={GOOD}
      strokeWidth="2"
      strokeLinecap="round"
      strokeLinejoin="round"
    />
  );
  const doneCards: [string, string, string][] = [
    screener?.intake
      ? ["Five questions", "idea, grade band, time,", "materials, your experience"]
      : ["Questions skipped", "screened on the idea text", "alone, with no form answers"],
    ["The conversation", "one question at a time,", "until you called it"],
    ["You said ready", "your call to make —", "the AI does not end it"],
  ];
  const skillCards: [string, string, string, string][] = [
    [
      "Which path is this?",
      "idea.level_classification",
      level ? `Level ${level.slice(-1)} · ${LEVEL_LABEL[level]}` : "classified",
      "scored across five signals",
    ],
    [
      "Can it actually work?",
      "idea.feasibility",
      verdict ? VERDICT_LABEL[verdict] : "screened",
      "time, materials, safety, you",
    ],
    ["Draft the days", "curriculum.roadmap", "the plan you just read", "with a real shopping list"],
  ];

  return (
    <div className="animate-fade-in flex-1 space-y-4 py-2">
      <div className="rounded-2xl border border-[#6E5E42]/20 bg-white/50 px-5 py-4 shadow-xl shadow-[#5A4A2E]/10 backdrop-blur-sm">
        <h2 className="text-lg font-semibold text-[#2B2419]">{heading}</h2>
        <p className="mt-1 text-sm text-[#2B2419]/65">{intro}</p>

        <svg
          viewBox={`0 0 760 ${height}`}
          role="img"
          aria-label={
            nextStage
              ? `Next up: ${nextStage}${nextLesson ? ` for ${nextLesson}` : ""}`
              : "Every Architect stage is approved"
          }
          className="mt-4 w-full"
          fontFamily="inherit"
        >
          <defs>
            <marker
              id="handoff-arrow"
              viewBox="0 0 10 10"
              refX="9"
              refY="5"
              markerWidth="6"
              markerHeight="6"
              orient="auto-start-reverse"
            >
              <path d="M0 0L10 5L0 10z" fill={QUIET} fillOpacity="0.55" />
            </marker>
          </defs>

          <g stroke={QUIET} strokeOpacity="0.55" strokeWidth="1.25" fill="none">
            {screener && (
              <>
                <path d="M380 120V134" markerEnd="url(#handoff-arrow)" />
                <path d="M380 264V278" markerEnd="url(#handoff-arrow)" />
                <path d="M248 76H262" markerEnd="url(#handoff-arrow)" />
                <path d="M497 76H511" markerEnd="url(#handoff-arrow)" />
                <path d="M248 212H262" markerEnd="url(#handoff-arrow)" />
                <path d="M497 212H511" markerEnd="url(#handoff-arrow)" />
              </>
            )}
            <path d={`M148 ${aY + 116}H162`} markerEnd="url(#handoff-arrow)" />
            <path d={`M297 ${aY + 116}H311`} markerEnd="url(#handoff-arrow)" />
            <path d={`M446 ${aY + 116}H460`} markerEnd="url(#handoff-arrow)" />
            <path d={`M595 ${aY + 116}H609`} markerEnd="url(#handoff-arrow)" />
            <path d={`M380 ${aY + 182}V${aY + 196}`} markerEnd="url(#handoff-arrow)" />
            <path d={`M248 ${nY + 75}H262`} markerEnd="url(#handoff-arrow)" />
            <path d={`M497 ${nY + 75}H511`} markerEnd="url(#handoff-arrow)" />
          </g>

          {screener && (
          <>
          {/* Band 1 — the part the teacher did */}
          <rect
            x="4"
            y="8"
            width="752"
            height="112"
            rx="10"
            fill="none"
            stroke={QUIET}
            strokeOpacity="0.25"
            strokeWidth="1.25"
          />
          <text x="16" y="28" fontSize="13" fontWeight="600" fill={INK}>
            Done · before any skill ran
          </text>
          {doneCards.map(([title, l1, l2], i) => (
            <g key={title}>
              <rect
                x={cardX[i]}
                y="40"
                width={cardW}
                height="72"
                rx="8"
                fill={GOOD}
                fillOpacity="0.1"
                stroke={GOOD}
                strokeWidth="1.5"
              />
              {tick(cardX[i] + 14, 56)}
              <text x={cardX[i] + 34} y="62" fontSize="13" fontWeight="600" fill={INK}>
                {title}
              </text>
              <text x={cardX[i] + 14} y="81" fontSize="11.5" fill={QUIET}>
                {l1}
              </text>
              <text x={cardX[i] + 14} y="98" fontSize="11.5" fill={QUIET}>
                {l2}
              </text>
            </g>
          ))}

          {/* Band 2 — the three screener skills */}
          <rect
            x="4"
            y="136"
            width="752"
            height="128"
            rx="10"
            fill="none"
            stroke={QUIET}
            strokeOpacity="0.25"
            strokeWidth="1.25"
          />
          <text x="16" y="156" fontSize="13" fontWeight="600" fill={INK}>
            Done · the Idea Screener, three skills in a row
          </text>
          {skillCards.map(([title, skill, state, detail], i) => (
            <g key={skill}>
              <rect
                x={cardX[i]}
                y="168"
                width={cardW}
                height="88"
                rx="8"
                fill={GOOD}
                fillOpacity="0.1"
                stroke={GOOD}
                strokeWidth="1.5"
              />
              {tick(cardX[i] + 14, 183)}
              <text x={cardX[i] + 34} y="189" fontSize="13" fontWeight="600" fill={INK}>
                {title}
              </text>
              <text x={cardX[i] + 14} y="208" fontSize="11.5" fill={INK}>
                {skill}
              </text>
              <text x={cardX[i] + 14} y="226" fontSize="11.5" fontWeight="600" fill={GOOD}>
                {state}
              </text>
              <text x={cardX[i] + 14} y="244" fontSize="11.5" fill={QUIET}>
                {detail}
              </text>
            </g>
          ))}

          </>
          )}

          {/* Band 3 — the Architect track, coloured by what has actually run */}
          <rect
            x="4"
            y={aY}
            width="752"
            height="182"
            rx="10"
            fill="none"
            stroke={QUIET}
            strokeOpacity="0.25"
            strokeWidth="1.25"
          />
          <text x="16" y={aY + 20} fontSize="13" fontWeight="600" fill={INK}>
            {nextStage ? "Next · the Curriculum Architect" : "Done · the Curriculum Architect"}
          </text>
          <text x="16" y={aY + 36} fontSize="11.5" fill={QUIET}>
            Fixed order. A hard gate stops the run for a human to approve before the next stage.
          </text>
          {track.map((stage, i) => {
            const mid = colX[i] + colW / 2;
            const done = stage.state === "done";
            const partial = stage.state === "partial";
            return (
              <g key={stage.id}>
                <text
                  x={mid}
                  y={aY + 64}
                  fontSize="13"
                  fontWeight="600"
                  textAnchor="middle"
                  fill={INK}
                >
                  {stage.id}
                </text>
                <text x={mid} y={aY + 78} fontSize="11.5" textAnchor="middle" fill={QUIET}>
                  {stage.label}
                </text>
                <rect
                  x={colX[i]}
                  y={aY + 88}
                  width={colW}
                  height="56"
                  rx="8"
                  fill={done ? GOOD : partial ? QUIET : "none"}
                  fillOpacity={done ? 0.12 : partial ? 0.08 : 1}
                  stroke={done ? GOOD : QUIET}
                  strokeOpacity={done ? 1 : 0.3}
                  strokeWidth={done ? 1.5 : 1.25}
                />
                {stage.active && (
                  <rect
                    x={colX[i] - 4}
                    y={aY + 84}
                    width={colW + 8}
                    height="64"
                    rx="11"
                    fill="none"
                    stroke={NEXT}
                    strokeWidth="2"
                  />
                )}
                <text
                  x={mid}
                  y={aY + 112}
                  fontSize="11.5"
                  fontWeight={done || stage.active ? "600" : undefined}
                  textAnchor="middle"
                  fill={done ? GOOD : stage.active || partial ? INK : QUIET}
                >
                  {stage.headline}
                </text>
                <text x={mid} y={aY + 132} fontSize="11.5" textAnchor="middle" fill={QUIET}>
                  {stage.gate} gate
                </text>
                {stage.active && (
                  <g>
                    <rect
                      x={colX[i]}
                      y={aY + 152}
                      width={colW}
                      height="20"
                      rx="6"
                      fill={NEXT}
                      fillOpacity="0.12"
                      stroke={NEXT}
                      strokeWidth="1.5"
                    />
                    <text
                      x={mid}
                      y={aY + 166}
                      fontSize="11"
                      fontWeight="600"
                      textAnchor="middle"
                      fill={INK}
                    >
                      NEXT UP
                    </text>
                  </g>
                )}
              </g>
            );
          })}

          {/* Band 4 — the fork. Both branches exist upstream, neither here. */}
          <path
            d={`M379 ${aY + 182}V${aY + 192}H191V${nY + 30}`}
            fill="none"
            stroke={QUIET}
            strokeOpacity="0.55"
            strokeWidth="1.25"
            strokeDasharray="5 4"
            markerEnd="url(#handoff-arrow)"
          />
          <path
            d={`M677 ${aY + 182}V${aY + 192}H569V${nY + 30}`}
            fill="none"
            stroke={QUIET}
            strokeOpacity="0.55"
            strokeWidth="1.25"
            strokeDasharray="5 4"
            markerEnd="url(#handoff-arrow)"
          />
          <text x="285" y={nY + 18} fontSize="11.5" textAnchor="middle" fill={QUIET}>
            from S2
          </text>
          <text x="623" y={nY + 18} fontSize="11.5" textAnchor="middle" fill={QUIET}>
            from S4
          </text>

          {FORKS.map((fork) => {
            const panelH = 56 + fork.nodes.length * 46 + (fork.nodes.length - 1) * 12 + 12;
            const centre = fork.x + 175;
            return (
              <g key={fork.caption}>
                <rect
                  x={fork.x}
                  y={nY + 34}
                  width="350"
                  height={panelH}
                  rx="10"
                  fill="none"
                  stroke={QUIET}
                  strokeOpacity="0.3"
                  strokeWidth="1.25"
                  strokeDasharray="5 4"
                />
                <text
                  x={fork.x + 16}
                  y={nY + 56}
                  fontSize="13"
                  fontWeight="600"
                  fill={QUIET}
                >
                  {fork.caption}
                </text>
                <text x={fork.x + 16} y={nY + 72} fontSize="11.5" fill={QUIET}>
                  {fork.note}
                </text>
                {fork.nodes.map(([title, detail], i) => {
                  const y = nY + 90 + i * 58;
                  return (
                    <g key={title}>
                      {i > 0 && (
                        <path
                          d={`M${centre} ${y - 12}V${y - 2}`}
                          fill="none"
                          stroke={QUIET}
                          strokeOpacity="0.55"
                          strokeWidth="1.25"
                          markerEnd="url(#handoff-arrow)"
                        />
                      )}
                      <rect
                        x={fork.x + 16}
                        y={y}
                        width="318"
                        height="46"
                        rx="8"
                        fill="none"
                        stroke={QUIET}
                        strokeOpacity="0.3"
                        strokeWidth="1.25"
                      />
                      <text
                        x={fork.x + 32}
                        y={y + 19}
                        fontSize="13"
                        fontWeight="600"
                        fill={QUIET}
                      >
                        {title}
                      </text>
                      <text x={fork.x + 32} y={y + 36} fontSize="11.5" fill={QUIET}>
                        {detail}
                      </text>
                    </g>
                  );
                })}
              </g>
            );
          })}
        </svg>
      </div>

      {callout}

      <div className="flex flex-wrap items-center gap-3">
        <button
          type="button"
          onClick={onBack}
          className="rounded-full border border-[#6E5E42]/30 bg-white/50 px-4 py-2 text-sm text-[#2B2419] transition-colors hover:border-[#6E5E42]/50 hover:bg-white/70"
        >
          {backLabel}
        </button>
        <button
          type="button"
          onClick={onStartOver}
          className="text-sm text-[#2B2419]/55 underline underline-offset-4 transition-colors hover:text-[#2B2419]"
        >
          {startOverLabel}
        </button>
        <button
          type="button"
          onClick={() => setHash("pipeline")}
          className="ml-auto text-sm text-[#2B2419]/55 underline underline-offset-4 transition-colors hover:text-[#2B2419]"
        >
          See the whole pipeline
        </button>
      </div>
    </div>
  );
}

// The owner's whole pipeline, with this repo's coverage shaded onto it.
//
// This is deliberately a second drawing rather than more bands on the handoff
// view: that one answers "where does my project stand", which only makes sense
// for the stages that exist here. This one answers "how much of the pipeline
// exists here at all", so it has to show the stages that do not.
//
// Every row is transcribed from the skill tables in
// CURRICULUM_SKILLS_QUICK_REFERENCE.md (the owner's overview, 30 October
// 2026); the coverage column is docs/ARCHITECTURE_FINDINGS.md §3.11.
type Coverage = "built" | "stub" | "absent";
type PipeNode = { title: string; intent: string; here: string; cover: Coverage };

// Skills 1-4 run in order, and each one takes the previous one's full handoff.
// Names are set two lines deep because the real ones do not fit a quarter of
// the canvas, and abbreviating someone else's skill names is worse than wrapping.
const SPINE: { num: string; name: [string, string]; intent: string; here: string; cover: Coverage }[] =
  [
    {
      num: "Skill 1",
      name: ["Curriculum", "Architect"],
      intent: "coverage and gaps",
      here: "Future stub only",
      cover: "stub",
    },
    {
      num: "Skill 2",
      name: ["Curriculum", "Planner"],
      intent: "scope, capabilities",
      here: "S1 domain plan",
      cover: "built",
    },
    {
      num: "Skill 3",
      name: ["System Concept", "Generator"],
      intent: "picks the system",
      here: "nothing here",
      cover: "absent",
    },
    {
      num: "Skill 4",
      name: ["Lesson", "Builder"],
      intent: "lesson architecture",
      here: "S2 lesson architecture",
      cover: "built",
    },
  ];

// Skill 4's reviewed architecture is where the pipeline forks. Both branches
// read the same revision; neither waits for the other.
const BRANCHES: { x: number; caption: string; notes: [string, string]; nodes: PipeNode[] }[] = [
  {
    x: 16,
    caption: "Pre-POC path",
    notes: [
      "Planning and parts. None of it buys anything.",
      "4.2 A and 4.3 inform each other, both ways.",
    ],
    nodes: [
      {
        title: "4.1 Feasibility Review",
        intent: "time, prep, resources, instructor attention",
        here: "nothing here — and it is two gates, not one",
        cover: "absent",
      },
      {
        title: "Instructor decision",
        intent: "the teaching-approach call, by a human",
        here: "no chain should ever satisfy this one",
        cover: "absent",
      },
      {
        title: "4.2 A BOM Review",
        intent: "sourced parts, vendor links, real prices",
        here: "architect.t_bom · Future, blocked",
        cover: "stub",
      },
      {
        title: "4.3 Prototype Planner",
        intent: "a bounded reference build, no tests claimed",
        here: "nothing here",
        cover: "absent",
      },
      {
        title: "4.2 B BOM Review",
        intent: "the actual shopping list, reconciled",
        here: "accepted, not bought — no gate for that",
        cover: "absent",
      },
    ],
  },
  {
    x: 384,
    caption: "Content and deck path",
    notes: [
      "Starts only after the human review of Skill 4.",
      "A rendered deck is not classroom acceptance.",
    ],
    nodes: [
      {
        title: "Skill 5 Lesson Content Architect",
        intent: "content blocks — no slide text",
        here: "S3 lesson content",
        cover: "built",
      },
      {
        title: "Skill 6 Slide Architect",
        intent: "slide sequence and pacing",
        here: "S4 slide outline",
        cover: "built",
      },
      {
        title: "Skill 7 Slide Author",
        intent: "slide text, media and notes spec",
        here: "nothing here",
        cover: "absent",
      },
      {
        title: "Skill 8 Slide Builder",
        intent: "how the deck gets assembled",
        here: "nothing here",
        cover: "absent",
      },
      {
        title: "Skill 9 PowerPoint Builder",
        intent: "renders or patches the approved deck",
        here: "export.pptx raises NotImplementedError",
        cover: "stub",
      },
    ],
  },
];

// Drawn as a third branch rather than a straight continuation: upstream calls
// these optional, and a mechanical course never reaches them.
const CODE_PATH: { caption: string; notes: [string, string]; nodes: PipeNode[] } = {
  caption: "Optional code path",
  notes: [
    "Snapshot entrypoints kept for continuity — no production-v2 counterpart, and not required stages.",
    "Use only where the chosen course actually needs implementation code.",
  ],
  nodes: [
    {
      title: "CodeA Code Architect",
      intent: "structure, reveal strategy",
      here: "architect.t_code · Future",
      cover: "stub",
    },
    {
      title: "CodeB Code Author",
      intent: "bring-up and starter code",
      here: "architect.t_code · Future",
      cover: "stub",
    },
    {
      title: "CodeC Code Teaching",
      intent: "notes and diagrams only",
      here: "architect.t_code · Future",
      cover: "stub",
    },
  ],
};

const COVER_LABEL: Record<Coverage, string> = {
  built: "built here",
  stub: "a Future stub, nothing runs",
  absent: "no counterpart at all",
};

function PipelineStage({ onBack }: { onBack: () => void }) {
  // One box drawing per coverage state, so a reader can tell what exists from
  // the outline alone without matching colours to the legend.
  const box = (x: number, y: number, w: number, h: number, cover: Coverage) => {
    const stroke = cover === "built" ? GOOD : cover === "stub" ? SOON : QUIET;
    return (
      <rect
        x={x}
        y={y}
        width={w}
        height={h}
        rx="8"
        fill={cover === "absent" ? "none" : stroke}
        fillOpacity={cover === "absent" ? undefined : cover === "built" ? 0.1 : 0.08}
        stroke={stroke}
        strokeOpacity={cover === "absent" ? 0.35 : 1}
        strokeWidth={cover === "absent" ? 1.25 : 1.5}
        strokeDasharray={cover === "absent" ? "5 4" : undefined}
      />
    );
  };
  const hereFill = (cover: Coverage) => (cover === "built" ? GOOD : cover === "stub" ? SOON : QUIET);

  const spineX = [16, 206, 396, 586];
  const spineY = 36;
  const spineH = 112;
  const busY = 186;
  const panelY = 202;
  const headerH = 62;
  const nodeH = 74;
  const pitch = 88;
  const panelH = headerH + 5 * nodeH + 4 * 14 + 12;
  const codeY = 730;
  const codeX = [30, 268, 506];
  const legendY = 894;

  return (
    <div className="animate-fade-in flex-1 space-y-4 py-2">
      <div className="rounded-2xl border border-[#6E5E42]/20 bg-white/50 px-5 py-4 shadow-xl shadow-[#5A4A2E]/10 backdrop-blur-sm">
        <h2 className="text-lg font-semibold text-[#2B2419]">The whole pipeline</h2>
        <p className="mt-1 text-sm text-[#2B2419]/65">
          Every stage the owner&rsquo;s pipeline defines, shaded by what exists here. Four of
          thirteen are built, three are placeholders that do not run, and six have no counterpart
          — so this is the map, not the status of any one project.
        </p>

        <svg
          viewBox={`0 0 760 ${legendY + 24}`}
          role="img"
          aria-label="The owner's thirteen-stage pipeline: Skills 1 to 4 in order, then a fork into the pre-POC path, the content and deck path, and an optional code path. Skills 2, 4, 5 and 6 are built here as S1, S2, S3 and S4; Skill 1, 4.2 A, 9 and the code path are placeholders; Skill 3, 4.1, the instructor decision, 4.3 and 4.2 B have no counterpart."
          className="mt-4 w-full"
          fontFamily="inherit"
        >
          <defs>
            <marker
              id="pipe-arrow"
              viewBox="0 0 10 10"
              refX="9"
              refY="5"
              markerWidth="6"
              markerHeight="6"
              orient="auto-start-reverse"
            >
              <path d="M0 0L10 5L0 10z" fill={QUIET} fillOpacity="0.55" />
            </marker>
          </defs>

          <text x="16" y="24" fontSize="13" fontWeight="600" fill={INK}>
            In order · each stage takes the whole previous handoff
          </text>

          {SPINE.map((s, i) => (
            <g key={s.num}>
              {i > 0 && (
                <path
                  d={`M${spineX[i] - 20} ${spineY + spineH / 2}h14`}
                  fill="none"
                  stroke={QUIET}
                  strokeOpacity="0.55"
                  strokeWidth="1.25"
                  markerEnd="url(#pipe-arrow)"
                />
              )}
              {box(spineX[i], spineY, 172, spineH, s.cover)}
              <text x={spineX[i] + 12} y={spineY + 20} fontSize="11" fontWeight="600" fill={QUIET}>
                {s.num}
              </text>
              <text x={spineX[i] + 12} y={spineY + 40} fontSize="13" fontWeight="600" fill={INK}>
                {s.name[0]}
              </text>
              <text x={spineX[i] + 12} y={spineY + 56} fontSize="13" fontWeight="600" fill={INK}>
                {s.name[1]}
              </text>
              <text x={spineX[i] + 12} y={spineY + 76} fontSize="11.5" fill={QUIET}>
                {s.intent}
              </text>
              <text
                x={spineX[i] + 12}
                y={spineY + 95}
                fontSize="11.5"
                fill={hereFill(s.cover)}
                fillOpacity={s.cover === "absent" ? 0.75 : 1}
              >
                {s.here}
              </text>
            </g>
          ))}

          {/* Blocking problems do not wait for the branch to finish: upstream
              says they go back before a reference build depends on them. */}
          <path
            d="M16 330H6V170H600V154"
            fill="none"
            stroke={QUIET}
            strokeOpacity="0.45"
            strokeWidth="1.25"
            strokeDasharray="4 4"
            markerEnd="url(#pipe-arrow)"
          />
          <text x="300" y="166" fontSize="10.5" fill={QUIET} fillOpacity="0.85">
            blocking scope or architecture issues return upstream
          </text>

          {/* The fork: one reviewed revision, three branches off it. */}
          <g fill="none" stroke={QUIET} strokeOpacity="0.55" strokeWidth="1.25">
            <path d={`M672 ${spineY + spineH}V${busY}`} />
            <path d={`M192 ${busY}H748`} />
            <path d={`M192 ${busY}V${panelY - 2}`} markerEnd="url(#pipe-arrow)" />
            <path d={`M560 ${busY}V${panelY - 2}`} markerEnd="url(#pipe-arrow)" />
            <path
              d={`M748 ${busY}V${codeY - 4}`}
              strokeDasharray="5 4"
              markerEnd="url(#pipe-arrow)"
            />
          </g>

          {BRANCHES.map((branch) => (
            <g key={branch.caption}>
              <rect
                x={branch.x}
                y={panelY}
                width="352"
                height={panelH}
                rx="10"
                fill="none"
                stroke={QUIET}
                strokeOpacity="0.25"
                strokeWidth="1.25"
              />
              <text x={branch.x + 14} y={panelY + 22} fontSize="13" fontWeight="600" fill={INK}>
                {branch.caption}
              </text>
              <text x={branch.x + 14} y={panelY + 39} fontSize="11.5" fill={QUIET}>
                {branch.notes[0]}
              </text>
              <text x={branch.x + 14} y={panelY + 54} fontSize="11.5" fill={QUIET}>
                {branch.notes[1]}
              </text>
              {branch.nodes.map((node, i) => {
                const y = panelY + headerH + i * pitch;
                return (
                  <g key={node.title}>
                    {i > 0 && (
                      <path
                        d={`M${branch.x + 176} ${y - 14}v10`}
                        fill="none"
                        stroke={QUIET}
                        strokeOpacity="0.55"
                        strokeWidth="1.25"
                        markerEnd="url(#pipe-arrow)"
                      />
                    )}
                    {box(branch.x + 14, y, 316, nodeH, node.cover)}
                    <text x={branch.x + 28} y={y + 22} fontSize="13" fontWeight="600" fill={INK}>
                      {node.title}
                    </text>
                    <text x={branch.x + 28} y={y + 41} fontSize="11.5" fill={QUIET}>
                      {node.intent}
                    </text>
                    <text
                      x={branch.x + 28}
                      y={y + 60}
                      fontSize="11.5"
                      fill={hereFill(node.cover)}
                      fillOpacity={node.cover === "absent" ? 0.75 : 1}
                    >
                      {node.here}
                    </text>
                  </g>
                );
              })}
            </g>
          ))}

          {/* 4.2 A and 4.3 are the one pair upstream calls mutual, so the edge
              between them is drawn both ways rather than as a straight chain. */}
          <path
            d={`M346 ${panelY + headerH + 2 * pitch + 37}C360 ${panelY + headerH + 2 * pitch + 37} 360 ${
              panelY + headerH + 3 * pitch + 37
            } 346 ${panelY + headerH + 3 * pitch + 37}`}
            fill="none"
            stroke={QUIET}
            strokeOpacity="0.55"
            strokeWidth="1.25"
            markerStart="url(#pipe-arrow)"
            markerEnd="url(#pipe-arrow)"
          />

          <rect
            x="16"
            y={codeY}
            width="728"
            height="148"
            rx="10"
            fill="none"
            stroke={QUIET}
            strokeOpacity="0.25"
            strokeWidth="1.25"
            strokeDasharray="5 4"
          />
          <text x="30" y={codeY + 20} fontSize="13" fontWeight="600" fill={INK}>
            {CODE_PATH.caption}
          </text>
          <text x="30" y={codeY + 37} fontSize="11.5" fill={QUIET}>
            {CODE_PATH.notes[0]}
          </text>
          <text x="30" y={codeY + 52} fontSize="11.5" fill={QUIET}>
            {CODE_PATH.notes[1]}
          </text>
          {CODE_PATH.nodes.map((node, i) => (
            <g key={node.title}>
              {i > 0 && (
                <path
                  d={`M${codeX[i] - 16} ${codeY + 62 + nodeH / 2}h10`}
                  fill="none"
                  stroke={QUIET}
                  strokeOpacity="0.55"
                  strokeWidth="1.25"
                  markerEnd="url(#pipe-arrow)"
                />
              )}
              {box(codeX[i], codeY + 62, 222, nodeH, node.cover)}
              <text x={codeX[i] + 12} y={codeY + 84} fontSize="13" fontWeight="600" fill={INK}>
                {node.title}
              </text>
              <text x={codeX[i] + 12} y={codeY + 103} fontSize="11.5" fill={QUIET}>
                {node.intent}
              </text>
              <text x={codeX[i] + 12} y={codeY + 122} fontSize="11.5" fill={hereFill(node.cover)}>
                {node.here}
              </text>
            </g>
          ))}

          {(["built", "stub", "absent"] as Coverage[]).map((cover, i) => (
            <g key={cover}>
              {box(16 + i * 240, legendY - 11, 14, 14, cover)}
              <text x={36 + i * 240} y={legendY} fontSize="11.5" fill={QUIET}>
                {COVER_LABEL[cover]}
              </text>
            </g>
          ))}
        </svg>
      </div>

      <div className="rounded-2xl border border-[#6E5E42]/20 bg-white/40 px-5 py-4">
        <h3 className="text-sm font-semibold text-[#2B2419]">What the shading is claiming</h3>
        <p className="mt-1.5 text-sm text-[#2B2419]/75">
          Green means a stage runs here and produces a validated artifact. Amber means something
          with that name exists and does not run — a Future placeholder, or in Skill 9&rsquo;s case
          an export that raises <code>NotImplementedError</code>. Dashed grey means there is no
          counterpart to point at.
        </p>
        <p className="mt-2 text-sm text-[#2B2419]/75">
          The four green stages are the recognisable middle of the pipeline. What is missing is the
          front — auditing existing coverage and choosing the system concept — and the half that
          touches real hardware and real money.
        </p>
        <p className="mt-2 text-xs text-[#2B2419]/55">
          Stage names, intents and boundaries are transcribed from the owner&rsquo;s
          CURRICULUM_SKILLS_QUICK_REFERENCE.md of 30 October 2026. The layout is this app&rsquo;s,
          not theirs. The coverage column is docs/ARCHITECTURE_FINDINGS.md §3.11, with §1.9 on the
          Skill 1 name collision and §1.10 on 4.1 being two gates.
        </p>
      </div>

      <div className="flex flex-wrap items-center gap-3">
        <button
          type="button"
          onClick={onBack}
          className="rounded-full border border-[#6E5E42]/30 bg-white/50 px-4 py-2 text-sm text-[#2B2419] transition-colors hover:border-[#6E5E42]/50 hover:bg-white/70"
        >
          Back
        </button>
      </div>
    </div>
  );
}

type SavedIdea = {
  kind: "idea";
  id: string;
  idea: string;
  title: string;
  saved: string;
  artifacts: string[];
  mock: boolean;
  verdict: string;
  score: number | null;
  level: string;
  level_label: string;
  sessions: number | null;
  days: number | null;
  shopping: number | null;
  intake: boolean;
};

function savedOn(iso: string) {
  const d = new Date(iso);
  return Number.isNaN(d.getTime())
    ? ""
    : d.toLocaleDateString(undefined, { month: "short", day: "numeric" });
}

// Offered beside the conversation, because screening a new idea is only one
// of the two things someone opens this page to do. The other is picking up
// work that already exists, and before this there was no way in from here.
// Shows the project that is actually furthest along rather than a generic
// link, so the next move is readable without clicking.
function PickUpStrip() {
  const [best, setBest] = useState<ProjectStatus | null>(null);
  const [count, setCount] = useState(0);

  useEffect(() => {
    let live = true;
    (async () => {
      try {
        const res = await fetch(`${API_BASE}/api/projects`);
        if (!res.ok) return;
        const data: { projects: ProjectStatus[]; advanceable: boolean } = await res.json();
        if (!live || !data.advanceable) return;
        const open = data.projects.filter((p) => p.next_stage && !p.blocked);
        setCount(open.length);
        // Most runs recorded wins: that is the one someone was last working on.
        setBest(open.slice().sort((a, b) => b.runs - a.runs)[0] ?? null);
      } catch {
        // A missing engine costs this strip and nothing else on the page.
      }
    })();
    return () => {
      live = false;
    };
  }, []);

  if (!best) return null;
  const target = best.next_stage + (best.next_lesson ? ` for ${best.next_lesson}` : "");

  return (
    <div className="mb-4 flex flex-wrap items-center justify-between gap-3 rounded-xl border border-[#6E5E42]/20 bg-white/40 px-4 py-3">
      <p className="text-sm text-[#2B2419]/70">
        Already have a project going?{" "}
        <span className="font-medium text-[#2B2419]">{best.id}</span> is waiting on{" "}
        <span className="font-medium text-[#2B2419]">{target}</span>
        {count > 1 ? `, and ${count - 1} other${count === 2 ? " is" : "s are"} open.` : "."}
      </p>
      <div className="flex shrink-0 items-center gap-3">
        <button
          type="button"
          onClick={() => setHash(`projects/${encodeURIComponent(best.id)}`)}
          className="rounded-full border border-[#6E5E42]/30 bg-white/60 px-4 py-2 text-sm text-[#2B2419] transition-colors hover:border-sky-400/50 hover:bg-white/80"
        >
          Pick it up
        </button>
        {count > 1 && (
          <button
            type="button"
            onClick={() => setHash("projects")}
            className="text-sm text-[#2B2419]/55 underline underline-offset-4 transition-colors hover:text-[#2B2419]"
          >
            See all
          </button>
        )}
      </div>
    </div>
  );
}

type ArchitectRun = {
  id: string;
  project: string;
  stage: string;
  version: string;
  status: string;
  lesson: string | null;
  created_at: string;
  approved_at: string | null;
  approved_by: string | null;
  valid: boolean;
  errors: string[];
  markdown: string | null;
  gate?: string;
  provider?: string;
};

// Running a stage and approving it are two steps here because they are two
// steps in the engine. v2 gates each stage on a human reading the output, so
// the button that runs it deliberately cannot be the button that clears it --
// see docs/ARCHITECTURE_FINDINGS.md on why a chain must not satisfy a gate.
function AdvancePanel({
  project,
  onChanged,
}: {
  project: ProjectStatus;
  onChanged: () => void;
}) {
  const [run, setRun] = useState<ArchitectRun | null>(null);
  const [busy, setBusy] = useState<"" | "run" | "approve" | "reject">("");
  const [error, setError] = useState<string | null>(null);
  const [open, setOpen] = useState(false);

  // A run left pending by an earlier visit -- or by the CLI -- is still
  // waiting on a human. Without this it would be invisible here and the Run
  // button would quietly start a second one beside it.
  useEffect(() => {
    let live = true;
    (async () => {
      try {
        const res = await fetch(
          `${API_BASE}/api/architect/runs?project=${encodeURIComponent(project.id)}`,
        );
        if (!res.ok) return;
        const data: { runs: ArchitectRun[] } = await res.json();
        const pending = data.runs.filter((r) => r.status === "pending");
        if (live && pending.length) setRun(pending[pending.length - 1]);
      } catch {
        // The panel still works; it just starts from a clean slate.
      }
    })();
    return () => {
      live = false;
    };
  }, [project.id]);

  async function post(path: string, body: Record<string, string>) {
    const res = await fetch(`${API_BASE}/api/architect/${path}`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    const data = await res.json().catch(() => null);
    if (!res.ok) throw new Error(data?.detail ?? `Server returned ${res.status}`);
    return data;
  }

  async function act(
    which: "run" | "approve" | "reject",
    fn: () => Promise<ArchitectRun>,
    after: (r: ArchitectRun) => void,
  ) {
    setBusy(which);
    setError(null);
    try {
      after(await fn());
    } catch (err) {
      setError(err instanceof Error ? err.message : "That did not go through.");
    } finally {
      setBusy("");
    }
  }

  const target =
    project.next_stage + (project.next_lesson ? ` for ${project.next_lesson}` : "");

  if (project.blocked) {
    return (
      <div className="mt-3 rounded-xl border border-amber-400/30 bg-amber-400/10 px-4 py-3">
        <h4 className="text-sm font-semibold text-amber-900">
          {project.next_stage} cannot be run from here
        </h4>
        <p className="mt-1 text-sm text-amber-900/80">{project.blocked}</p>
      </div>
    );
  }

  if (!project.next_stage) return null;

  return (
    <div className="mt-3 space-y-3">
      {!run && (
        <div className="flex flex-wrap items-center gap-3">
          <button
            type="button"
            onClick={() =>
              act("run", () => post("advance", { project: project.id }), setRun)
            }
            disabled={busy !== ""}
            className="rounded-full bg-gradient-to-br from-sky-500 to-indigo-500 px-4 py-2 text-sm font-medium text-white shadow-lg shadow-sky-500/20 transition-opacity disabled:opacity-50"
          >
            {busy === "run" ? `Running ${target}…` : `Run ${target}`}
          </button>
          <span className="text-xs text-[#2B2419]/55">
            Writes to the workspace, never to the read-only checkout.
          </span>
        </div>
      )}

      {run && (
        <div className="rounded-xl border border-[#6E5E42]/25 bg-white/60 px-4 py-3">
          <div className="flex flex-wrap items-baseline justify-between gap-2">
            <h4 className="text-sm font-semibold text-[#2B2419]">
              {run.stage}
              {run.lesson ? ` · ${run.lesson}` : ""} ran — waiting on you
            </h4>
            <code className="text-xs text-[#2B2419]/55">{run.id}</code>
          </div>
          <p className="mt-1 text-sm text-[#2B2419]/75">
            {run.valid
              ? "Output passed its schema. Read it, then approve or reject — the gate is yours, not the model's."
              : "Output did not pass its schema."}
          </p>
          {!!run.errors.length && (
            <ul className="mt-2 list-inside list-disc text-sm text-amber-800">
              {run.errors.slice(0, 5).map((e) => (
                <li key={e}>{e}</li>
              ))}
            </ul>
          )}

          {run.markdown && (
            <>
              <button
                type="button"
                onClick={() => setOpen(!open)}
                className="mt-2 text-xs text-[#2B2419]/55 underline underline-offset-4 transition-colors hover:text-[#2B2419]"
              >
                {open ? "Hide what it produced" : "Read what it produced"}
              </button>
              {open && (
                <pre className="mt-2 max-h-72 overflow-auto rounded-lg bg-[#2B2419]/5 px-3 py-2 text-xs whitespace-pre-wrap text-[#2B2419]/80">
                  {run.markdown}
                </pre>
              )}
            </>
          )}

          <div className="mt-3 flex flex-wrap items-center gap-3">
            <button
              type="button"
              onClick={() =>
                act(
                  "approve",
                  () => post("approve", { project: project.id, run_id: run.id }),
                  () => {
                    setRun(null);
                    setOpen(false);
                    onChanged();
                  },
                )
              }
              disabled={busy !== ""}
              className="rounded-full bg-emerald-600 px-4 py-2 text-sm font-medium text-white shadow-lg shadow-emerald-600/20 transition-opacity disabled:opacity-50"
            >
              {busy === "approve" ? "Approving…" : "Approve and move on"}
            </button>
            <button
              type="button"
              onClick={() =>
                act(
                  "reject",
                  () => post("reject", { project: project.id, run_id: run.id }),
                  () => {
                    setRun(null);
                    setOpen(false);
                    onChanged();
                  },
                )
              }
              disabled={busy !== ""}
              className="text-sm text-[#2B2419]/55 underline underline-offset-4 transition-colors hover:text-[#2B2419]"
            >
              {busy === "reject" ? "Rejecting…" : "Reject it"}
            </button>
          </div>
        </div>
      )}

      {error && (
        <div className="flex items-start gap-2 rounded-xl border border-amber-400/30 bg-amber-400/10 px-4 py-3 text-sm text-amber-800">
          <WarningIcon className="mt-0.5 h-4 w-4 shrink-0" />
          {error}
        </div>
      )}
    </div>
  );
}

// Everything saved, in one place: Curriculum Architect projects, which have
// stages and run records, and screened ideas, which have neither. They are
// listed apart because nothing turns one into the other -- see
// docs/ARCHITECTURE_FINDINGS.md -- and merging them would hide that.
function ProjectsStage({ onClose }: { onClose: () => void }) {
  const [projects, setProjects] = useState<ProjectStatus[] | null>(null);
  const [ideas, setIdeas] = useState<SavedIdea[] | null>(null);
  const [engineError, setEngineError] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [advanceable, setAdvanceable] = useState(false);
  const [adoptable, setAdoptable] = useState<string[]>([]);
  const [adopting, setAdopting] = useState("");
  // Bumped after anything that changes engine state, to re-read it rather
  // than patch a local copy and risk the screen disagreeing with the runs.
  const [nonce, setNonce] = useState(0);
  const refetch = () => setNonce((n) => n + 1);

  const hash = useHash();
  const chosenProject = hash.match(/^#projects\/(.+)$/)?.[1];
  const chosenIdea = hash.match(/^#ideas\/(.+)$/)?.[1];

  useEffect(() => {
    let live = true;
    (async () => {
      try {
        const res = await fetch(`${API_BASE}/api/projects`);
        if (!res.ok) {
          const body = await res.json().catch(() => null);
          throw new Error(body?.detail ?? `Server returned ${res.status}`);
        }
        const data: {
          projects: ProjectStatus[];
          ideas: SavedIdea[];
          engine_error: string | null;
          advanceable: boolean;
          adoptable: string[];
        } = await res.json();
        if (!live) return;
        setProjects(data.projects);
        setIdeas(data.ideas);
        setEngineError(data.engine_error);
        setAdvanceable(data.advanceable);
        setAdoptable(data.adoptable ?? []);
      } catch (err) {
        if (live) setError(err instanceof Error ? err.message : "Could not load what is saved.");
      }
    })();
    return () => {
      live = false;
    };
  }, [nonce]);

  async function adopt(project: string) {
    setAdopting(project);
    setError(null);
    try {
      const res = await fetch(`${API_BASE}/api/architect/adopt`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ project }),
      });
      const body = await res.json().catch(() => null);
      if (!res.ok) throw new Error(body?.detail ?? `Server returned ${res.status}`);
      refetch();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not bring that project over.");
    } finally {
      setAdopting("");
    }
  }

  const project = projects?.find((p) => p.id === decodeURIComponent(chosenProject ?? "")) ?? null;
  const idea = ideas?.find((i) => i.id === decodeURIComponent(chosenIdea ?? "")) ?? null;
  const roadmapCount = ideas?.filter((i) => i.artifacts.includes("roadmap")).length ?? 0;

  if (project) {
    const target = project.next_stage + (project.next_lesson ? ` for ${project.next_lesson}` : "");
    const lessonFlag = project.next_lesson ? ` --lesson ${project.next_lesson}` : "";
    return (
      <HandoffStage
        screener={null}
        track={project.stages}
        nextStage={project.next_stage}
        nextLesson={project.next_lesson}
        heading={`${project.id} — where it stands`}
        intro={`${project.note}. ${project.runs} run${
          project.runs === 1 ? "" : "s"
        } recorded. This project was created directly in the engine, so it has no questionnaire or screening record.`}
        callout={
          <div
            className={`rounded-2xl border-2 px-5 py-4 ${
              project.next_stage
                ? "border-sky-500/40 bg-sky-400/10"
                : "border-emerald-500/40 bg-emerald-400/10"
            }`}
          >
            <h3 className="text-sm font-semibold text-[#2B2419]">
              {project.next_stage ? `Next up: ${target}` : "Nothing queued — every stage approved"}
            </h3>
            {project.next_stage ? (
              <>
                <code className="mt-2 block overflow-x-auto rounded-lg bg-white/60 px-3 py-2 text-xs text-[#2B2419]">
                  orchestrator_v2 run-skill {project.next_stage} --project {project.id}
                  {lessonFlag}
                </code>
                <p className="mt-2 text-sm text-[#2B2419]/75">
                  {project.next_gate === "hard"
                    ? "Its gate is hard, so the run stops there for a human to approve before the next stage can start."
                    : "Its gate is soft, so it carries on without stopping for approval."}
                </p>
              </>
            ) : (
              <p className="mt-1.5 text-sm text-[#2B2419]/75">
                The next move is an export, not another stage — and the deck stages above are the
                ones that do not exist yet.
              </p>
            )}
            {advanceable ? (
              <AdvancePanel project={project} onChanged={refetch} />
            ) : (
              project.next_stage && (
                <p className="mt-2 text-sm text-[#2B2419]/75">
                  Nothing can be run from here yet: no workspace has been built, and the only
                  other root is the read-only checkout. Build one with{" "}
                  <code>python -m pipeline.workspace init --project {project.id}</code>.
                </p>
              )
            )}
            <p className="mt-2 text-xs text-[#2B2419]/55">
              An approval records that a human cleared the stage. It does not record whether the
              content came from a live model.
            </p>
          </div>
        }
        onBack={() => setHash("projects")}
        backLabel="Back to the list"
        onStartOver={onClose}
        startOverLabel="Leave the browser"
      />
    );
  }

  if (idea) {
    const level = (["level_1", "level_2", "level_3"] as const).find((l) => l === idea.level) ?? null;
    const verdict =
      (["feasible", "feasible_with_changes", "needs_more_info", "not_feasible"] as const).find(
        (v) => v === idea.verdict,
      ) ?? null;
    const shape = [
      idea.days ? `${idea.days} days` : null,
      idea.sessions ? `${idea.sessions} sessions` : null,
      idea.shopping ? `${idea.shopping} parts` : null,
    ]
      .filter(Boolean)
      .join(" · ");
    return (
      <HandoffStage
        screener={{ level, verdict, intake: idea.intake }}
        track={FRESH_TRACK}
        nextStage="S1"
        nextLesson=""
        heading={idea.title}
        intro={`Screened ${savedOn(idea.saved)}${shape ? `. ${shape}` : ""}. ${
          idea.mock
            ? "This one ran in mock mode, so the content is placeholder."
            : "Saved in output/, with no Curriculum Architect stages of its own."
        }`}
        callout={
          <div className="rounded-2xl border-2 border-sky-500/40 bg-sky-400/10 px-5 py-4">
            <h3 className="text-sm font-semibold text-[#2B2419]">
              Next up: this has to become a project
            </h3>
            <p className="mt-1.5 text-sm text-[#2B2419]/75">
              The roadmap is saved, but nothing in the pipeline turns one into a Curriculum
              Architect project, so S1 cannot start from it. Today that crossing is a hand-run{" "}
              <code>orchestrator_v2 create-project</code>.
            </p>
            <p className="mt-2 text-xs text-[#2B2419]/55">
              {roadmapCount} roadmap{roadmapCount === 1 ? " has" : "s have"} been saved and none
              has crossed into the engine. That is a gap in the pipeline, not a problem with this
              idea.
            </p>
          </div>
        }
        onBack={() => setHash("projects")}
        backLabel="Back to the list"
        onStartOver={onClose}
        startOverLabel="Leave the browser"
      />
    );
  }

  return (
    <div className="animate-fade-in flex-1 space-y-4 py-2">
      <div className="rounded-2xl border border-[#6E5E42]/20 bg-white/50 px-5 py-4 shadow-xl shadow-[#5A4A2E]/10 backdrop-blur-sm">
        <h2 className="text-lg font-semibold text-[#2B2419]">Existing projects</h2>
        <p className="mt-1 text-sm text-[#2B2419]/65">
          Everything saved so far. Pick any of them to see where it sits and what would run next.
        </p>

        {error && (
          <div className="mt-4 flex items-start gap-2 rounded-xl border border-amber-400/30 bg-amber-400/10 px-4 py-3 text-sm text-amber-800">
            <WarningIcon className="mt-0.5 h-4 w-4 shrink-0" />
            {error}
          </div>
        )}
        {engineError && (
          <div className="mt-4 flex items-start gap-2 rounded-xl border border-amber-400/30 bg-amber-400/10 px-4 py-3 text-sm text-amber-800">
            <WarningIcon className="mt-0.5 h-4 w-4 shrink-0" />
            Couldn&rsquo;t read the Curriculum Architect engine ({engineError}) &mdash; showing
            saved ideas only.
          </div>
        )}
        {!projects && !ideas && !error && (
          <p className="mt-4 text-sm text-[#2B2419]/55">Reading what is saved…</p>
        )}

        {!!projects?.length && (
          <>
            <h3 className="mt-5 text-sm font-semibold text-[#2B2419]">
              In the Curriculum Architect ({projects.length})
            </h3>
            <p className="text-xs text-[#2B2419]/55">
              Created in the engine. These have stages and run records.
            </p>
            <div className="mt-2 space-y-2">
              {projects.map((p) => (
                <button
                  key={p.id}
                  type="button"
                  onClick={() => setHash(`projects/${encodeURIComponent(p.id)}`)}
                  className="block w-full rounded-xl border border-[#6E5E42]/20 bg-white/50 px-4 py-3 text-left transition-colors hover:border-sky-400/50 hover:bg-white/80"
                >
                  <div className="flex flex-wrap items-baseline justify-between gap-2">
                    <span className="font-medium text-[#2B2419]">{p.id}</span>
                    <span className="text-xs text-[#2B2419]/55">
                      {p.next_stage
                        ? `next: ${p.next_stage}${p.next_lesson ? ` for ${p.next_lesson}` : ""}`
                        : "every stage approved"}
                    </span>
                  </div>
                  <p className="mt-0.5 text-sm text-[#2B2419]/65">{p.note}</p>
                  <div className="mt-2 flex flex-wrap items-center gap-1.5">
                    {p.stages.map((s) => (
                      <span
                        key={s.id}
                        title={`${s.id} — ${s.headline}`}
                        className={`rounded px-1.5 py-0.5 text-[11px] font-medium ${
                          s.state === "done"
                            ? "bg-emerald-400/20 text-emerald-800"
                            : s.state === "partial"
                              ? "bg-amber-400/20 text-amber-800"
                              : "bg-[#6E5E42]/10 text-[#2B2419]/45"
                        } ${s.active ? "ring-1 ring-sky-500/60" : ""}`}
                      >
                        {s.id}
                      </span>
                    ))}
                    <span className="ml-1 text-[11px] text-[#2B2419]/45">
                      {p.runs} run{p.runs === 1 ? "" : "s"}
                    </span>
                  </div>
                </button>
              ))}
            </div>
          </>
        )}

        {!!adoptable.length && (
          <>
            <h3 className="mt-6 text-sm font-semibold text-[#2B2419]">
              In the read-only checkout ({adoptable.length})
            </h3>
            <p className="text-xs text-[#2B2419]/55">
              These exist but cannot be touched where they are. Copy one here, with its run
              history, and it becomes workable.
            </p>
            <div className="mt-2 space-y-2">
              {adoptable.map((id) => (
                <div
                  key={id}
                  className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-dashed border-[#6E5E42]/30 bg-white/30 px-4 py-3"
                >
                  <span className="font-medium text-[#2B2419]">{id}</span>
                  <button
                    type="button"
                    onClick={() => adopt(id)}
                    disabled={adopting !== ""}
                    className="rounded-full border border-[#6E5E42]/30 bg-white/60 px-3 py-1.5 text-sm text-[#2B2419] transition-colors hover:border-sky-400/50 disabled:opacity-50"
                  >
                    {adopting === id ? "Copying…" : "Bring it over"}
                  </button>
                </div>
              ))}
            </div>
          </>
        )}

        {!!ideas?.length && (
          <>
            <h3 className="mt-6 text-sm font-semibold text-[#2B2419]">
              Screened ideas ({ideas.length})
            </h3>
            <p className="text-xs text-[#2B2419]/55">
              Saved by the Idea Screener. None has become a project yet.
            </p>
            <div className="mt-2 space-y-2">
              {ideas.map((i) => (
                <button
                  key={i.id}
                  type="button"
                  onClick={() => setHash(`ideas/${encodeURIComponent(i.id)}`)}
                  className="block w-full rounded-xl border border-[#6E5E42]/20 bg-white/40 px-4 py-3 text-left transition-colors hover:border-sky-400/50 hover:bg-white/80"
                >
                  <div className="flex flex-wrap items-baseline justify-between gap-2">
                    <span className="font-medium text-[#2B2419]">{i.title}</span>
                    <span className="shrink-0 text-xs text-[#2B2419]/55">{savedOn(i.saved)}</span>
                  </div>
                  <div className="mt-1.5 flex flex-wrap items-center gap-1.5 text-[11px]">
                    {i.mock && (
                      <span className="rounded bg-[#6E5E42]/15 px-1.5 py-0.5 font-medium text-[#2B2419]/55">
                        mock
                      </span>
                    )}
                    {i.level_label && (
                      <span className="rounded bg-cyan-400/15 px-1.5 py-0.5 font-medium text-cyan-800">
                        {i.level_label}
                      </span>
                    )}
                    {i.verdict && (
                      <span className="rounded bg-sky-400/15 px-1.5 py-0.5 font-medium text-sky-800">
                        {i.verdict.replace(/_/g, " ")}
                        {i.score !== null ? ` · ${i.score}` : ""}
                      </span>
                    )}
                    {i.days && (
                      <span className="rounded bg-emerald-400/15 px-1.5 py-0.5 font-medium text-emerald-800">
                        {i.days} days
                      </span>
                    )}
                    <span className="text-[#2B2419]/45">
                      {Array.from(new Set(i.artifacts)).sort().join(" · ")}
                    </span>
                  </div>
                </button>
              ))}
            </div>
          </>
        )}
      </div>

      <div>
        <button
          type="button"
          onClick={onClose}
          className="rounded-full border border-[#6E5E42]/30 bg-white/50 px-4 py-2 text-sm text-[#2B2419] transition-colors hover:border-[#6E5E42]/50 hover:bg-white/70"
        >
          Back to the screener
        </button>
      </div>
    </div>
  );
}

export default function Page() {
  // The questionnaire runs first, then the screener; the handoff view opens
  // once a roadmap exists and shows what the Architect would run next.
  const [stage, setStage] = useState<"questionnaire" | "screener" | "handoff">(
    "questionnaire",
  );
  // The project browser rides on the URL hash, so opening it never disturbs
  // the screening stage underneath -- closing it drops you back where you were.
  const hash = useHash();
  const view = hash.startsWith("#pipeline")
    ? "pipeline"
    : hash.startsWith("#projects") || hash.startsWith("#ideas")
      ? "projects"
      : stage;
  const [bank, setBank] = useState<QuestionBank | null>(null);
  const [bankError, setBankError] = useState<string | null>(null);
  const [answers, setAnswers] = useState<IntakeAnswers>({});

  const [messages, setMessages] = useState<Message[]>([]);
  const [busy, setBusy] = useState(false);
  const [partsPanelOpen, setPartsPanelOpen] = useState(false);
  const [partsPanelItems, setPartsPanelItems] = useState<SuggestedPart[]>([]);
  const [sessionLevel, setSessionLevel] = useState<Level | null>(null);
  const [suggestions, setSuggestions] = useState<string[]>([]);

  useEffect(() => {
    let live = true;
    (async () => {
      try {
        const res = await fetch(`${API_BASE}/api/questionnaire`);
        if (!res.ok) throw new Error(`Server returned ${res.status}`);
        const loaded: QuestionBank = await res.json();
        if (live) setBank(loaded);
      } catch (err) {
        // Without the bank there's no form to show, so fall through to the
        // screener rather than stranding the teacher on a dead screen.
        if (live) {
          setBankError(err instanceof Error ? err.message : "Could not load the questions.");
          setStage("screener");
        }
      }
    })();
    return () => {
      live = false;
    };
  }, []);

  // Only real answers travel to the API; the "__note" keys are UI-side detail
  // that pipeline/questionnaire.py has no question id for.
  function intakePayload(): IntakeAnswers | null {
    const out: IntakeAnswers = {};
    for (const [key, value] of Object.entries(answers)) {
      if (key.endsWith("__note")) continue;
      const empty = Array.isArray(value) ? value.length === 0 : !String(value).trim();
      if (empty) continue;
      const noteText = answers[`${key}__note`];
      if (Array.isArray(value) && typeof noteText === "string" && noteText.trim()) {
        out[key] = [...value, noteText.trim()];
      } else {
        out[key] = value;
      }
    }
    return Object.keys(out).length ? out : null;
  }

  const [interviewIdea, setInterviewIdea] = useState<string | null>(null);
  const [transcript, setTranscript] = useState<InterviewTurn[]>([]);
  const [interviewStatus, setInterviewStatus] = useState<"asking" | "ready">("asking");
  const [interviewInput, setInterviewInput] = useState("");
  const [interviewBusy, setInterviewBusy] = useState(false);
  const [interviewStarting, setInterviewStarting] = useState(false);
  const [roadmap, setRoadmap] = useState<Roadmap | null>(null);
  const [roadmapBusy, setRoadmapBusy] = useState(false);
  const [roadmapError, setRoadmapError] = useState<string | null>(null);

  function openPartsPanel(parts: SuggestedPart[]) {
    setPartsPanelItems(parts);
    setPartsPanelOpen(true);
  }

  function resetInterview() {
    setInterviewIdea(null);
    setTranscript([]);
    setInterviewStatus("asking");
    setRoadmap(null);
    setRoadmapError(null);
    setSessionLevel(null);
    setSuggestions([]);
    setInterviewStarting(false);
    setInterviewInput("");
  }

  async function handleInterviewSubmit(e: React.FormEvent) {
    e.preventDefault();
    await sendInterviewAnswer(interviewInput);
  }

  async function sendInterviewAnswer(raw: string) {
    const text = raw.trim();
    if (!text || interviewBusy) return;
    setInterviewInput("");
    setSuggestions([]);
    setInterviewBusy(true);

    const isFirstMessage = interviewIdea === null;
    const idea = interviewIdea ?? text;
    const nextTranscript = isFirstMessage ? transcript : [...transcript, { role: "prompter" as const, message: text }];
    if (isFirstMessage) {
      setInterviewIdea(text);
    } else {
      setTranscript(nextTranscript);
    }

    let level = sessionLevel;
    if (isFirstMessage && level === null) {
      try {
        const classifyRes = await fetch(`${API_BASE}/api/classify-level`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ idea: text }),
        });
        if (classifyRes.ok) {
          const classification: LevelClassification = await classifyRes.json();
          level = classification.level;
          setSessionLevel(classification.level);
        }
      } catch {
        // Classification is enrichment here, not a hard gate -- fall through
        // to the interview even if it fails.
      }
    }

    try {
      const res = await fetch(`${API_BASE}/api/interview-turn`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          idea,
          transcript: nextTranscript,
          level: level === "level_1" || level === "level_2" ? level : null,
          intake: intakePayload(),
        }),
      });
      if (!res.ok) {
        throw new Error(`Server returned ${res.status}`);
      }
      const turn: {
        status: "asking" | "ready";
        message: string;
        suggested_answers?: string[];
      } = await res.json();
      setTranscript((prev) => [...prev, { role: "ai", message: turn.message }]);
      setInterviewStatus(turn.status);
      setSuggestions(Array.isArray(turn.suggested_answers) ? turn.suggested_answers : []);
    } catch (err) {
      setTranscript((prev) => [
        ...prev,
        { role: "ai", message: err instanceof Error ? err.message : "Something went wrong." },
      ]);
    } finally {
      setInterviewBusy(false);
    }
  }

  async function handleGenerateRoadmap() {
    if (!interviewIdea || roadmapBusy) return;
    setRoadmapBusy(true);
    setRoadmapError(null);
    try {
      const res = await fetch(`${API_BASE}/api/generate-roadmap`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          idea: interviewIdea,
          transcript,
          level: sessionLevel === "level_1" || sessionLevel === "level_2" ? sessionLevel : null,
          intake: intakePayload(),
        }),
      });
      if (!res.ok) {
        throw new Error(`Server returned ${res.status}`);
      }
      const result: Roadmap = await res.json();
      setRoadmap(result);
    } catch (err) {
      setRoadmapError(err instanceof Error ? err.message : "Something went wrong.");
    } finally {
      setRoadmapBusy(false);
    }
  }

  async function runScreening(idea: string) {
    setBusy(true);
    setMessages((prev) => [
      ...prev,
      { role: "user", content: idea },
      { role: "assistant", status: "classifying" },
    ]);

    let level: Level | null = null;
    try {
      const classifyRes = await fetch(`${API_BASE}/api/classify-level`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ idea }),
      });
      if (!classifyRes.ok) {
        throw new Error(`Server returned ${classifyRes.status}`);
      }
      const classification: LevelClassification = await classifyRes.json();
      level = classification.level;
      setSessionLevel(classification.level);
      setMessages((prev) => [
        ...prev.slice(0, -1),
        { role: "assistant", status: "classified", classification },
      ]);
    } catch (err) {
      setMessages((prev) => [
        ...prev.slice(0, -1),
        {
          role: "assistant",
          status: "error",
          content: err instanceof Error ? err.message : "Something went wrong.",
        },
      ]);
      setBusy(false);
      return;
    }

    if (level === "level_3") {
      setMessages((prev) => [
        ...prev,
        { role: "assistant", status: "review-prompt", curriculumText: idea },
      ]);
      setBusy(false);
      return;
    }

    setMessages((prev) => [...prev, { role: "assistant", status: "thinking" }]);
    try {
      const res = await fetch(`${API_BASE}/api/screen-idea`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ idea, intake: intakePayload() }),
      });
      if (!res.ok) {
        throw new Error(`Server returned ${res.status}`);
      }
      const assessment: Assessment = await res.json();
      setMessages((prev) => [
        ...prev.slice(0, -1),
        { role: "assistant", status: "done", assessment, level: level as Level },
      ]);
      // Screening and roadmap-building are one flow: carry straight on into
      // the interview rather than making the teacher find a second tab.
      await openInterview(idea, level);
    } catch (err) {
      setMessages((prev) => [
        ...prev.slice(0, -1),
        {
          role: "assistant",
          status: "error",
          content: err instanceof Error ? err.message : "Something went wrong.",
        },
      ]);
    } finally {
      setBusy(false);
    }
  }

  // Opens the clarifying interview on an idea that's already been screened, and
  // asks the first question itself -- the idea is known, so there's nothing to
  // prompt the teacher for before Claude can start.
  async function openInterview(idea: string, level: Level | null) {
    setInterviewIdea(idea);
    setInterviewStarting(true);
    try {
      const res = await fetch(`${API_BASE}/api/interview-turn`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          idea,
          transcript: [],
          level: level === "level_1" || level === "level_2" ? level : null,
          intake: intakePayload(),
        }),
      });
      if (!res.ok) throw new Error(`Server returned ${res.status}`);
      const turn: {
        status: "asking" | "ready";
        message: string;
        suggested_answers?: string[];
      } = await res.json();
      setTranscript([{ role: "ai", message: turn.message }]);
      setInterviewStatus(turn.status);
      setSuggestions(Array.isArray(turn.suggested_answers) ? turn.suggested_answers : []);
    } catch (err) {
      setTranscript([
        {
          role: "ai",
          message:
            err instanceof Error
              ? `Couldn't start the follow-up questions: ${err.message}`
              : "Couldn't start the follow-up questions.",
        },
      ]);
    } finally {
      setInterviewStarting(false);
    }
  }

  // The feasibility result lives in the transcript rather than its own state,
  // so the handoff view reads the last screened verdict back out of it.
  const latestVerdict =
    [...messages].reverse().find((m) => m.role === "assistant" && m.status === "done")?.assessment
      ?.verdict ?? null;

  function startOver() {
    setMessages([]);
    setAnswers({});
    resetInterview();
    setRoadmap(null);
    setStage("questionnaire");
  }

  // The handoff out of the questionnaire: the first answer is the idea, so the
  // screener starts on it immediately rather than asking for it a second time.
  async function leaveQuestionnaire() {
    const idea = String(answers["idea_text"] ?? "").trim();
    setStage("screener");
    if (idea) await runScreening(idea);
  }

  async function handleReviewSubmit(curriculumText: string, constraints: string) {
    setBusy(true);
    setMessages((prev) => [...prev, { role: "assistant", status: "thinking" }]);
    try {
      const res = await fetch(`${API_BASE}/api/review-curriculum`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ curriculum_text: curriculumText, constraints: constraints || null }),
      });
      if (!res.ok) {
        throw new Error(`Server returned ${res.status}`);
      }
      const review: CurriculumReview = await res.json();
      setMessages((prev) => [
        ...prev.slice(0, -1),
        { role: "assistant", status: "review-done", review },
      ]);
    } catch (err) {
      setMessages((prev) => [
        ...prev.slice(0, -1),
        {
          role: "assistant",
          status: "error",
          content: err instanceof Error ? err.message : "Something went wrong.",
        },
      ]);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="relative isolate flex flex-1 flex-col overflow-hidden">
      {/* Warm glows sitting behind the glass. Low alpha so they tint the cream
          rather than colour it -- cool hues read as grey stains on this ground. */}
      <div className="pointer-events-none absolute inset-0 -z-10 overflow-hidden">
        <div className="absolute -top-24 -left-16 h-72 w-72 rounded-full bg-orange-300/30 blur-3xl" />
        <div className="absolute -top-32 right-0 h-80 w-80 rounded-full bg-amber-200/45 blur-3xl" />
        <div className="absolute bottom-10 left-0 h-64 w-64 rounded-full bg-teal-300/25 blur-3xl" />
        <div className="absolute bottom-0 right-10 h-72 w-72 rounded-full bg-rose-300/25 blur-3xl" />
      </div>

      <div className="relative z-10 mx-auto flex w-full max-w-3xl flex-1 flex-col px-4 py-6 md:py-10">
        <header className="flex items-center gap-4 pb-6">
          <div className="shrink-0 rounded-2xl bg-white p-2 shadow-lg shadow-[#5A4A2E]/10">
            <Image
              src="/stem-is-fun-logo.png"
              alt="STEM is Fun"
              width={360}
              height={172}
              priority
              className="h-10 w-auto"
            />
          </div>
          <div>
            <h1 className="text-xl font-semibold tracking-tight text-[#2B2419]">
              Idea Screener
            </h1>
            <p className="mt-0.5 text-sm text-[#2B2419]/65">
              Five questions, a feasibility read, then a roadmap &mdash; in one pass.
            </p>
          </div>
          {view !== "projects" && (
            <button
              type="button"
              onClick={() => setHash("projects")}
              className="ml-auto shrink-0 rounded-full border border-[#6E5E42]/30 bg-white/50 px-4 py-2 text-sm text-[#2B2419] transition-colors hover:border-[#6E5E42]/50 hover:bg-white/70"
            >
              Existing projects
            </button>
          )}
        </header>

        {view === "questionnaire" && bank && (
          <QuestionnaireStage
            bank={bank}
            answers={answers}
            setAnswers={setAnswers}
            onFinish={leaveQuestionnaire}
            onSkipAll={leaveQuestionnaire}
          />
        )}

        {view === "questionnaire" && !bank && !bankError && (
          <div className="rounded-2xl border border-[#6E5E42]/20 bg-white/40 px-5 py-4 text-sm text-[#2B2419]/55">
            Loading the questions…
          </div>
        )}

        {view === "projects" && <ProjectsStage onClose={() => setHash("")} />}

        {view === "pipeline" && <PipelineStage onBack={() => history.back()} />}

        {view === "handoff" && (
          <HandoffStage
            screener={{
              level: sessionLevel,
              verdict: latestVerdict,
              intake: !!intakePayload(),
            }}
            track={FRESH_TRACK}
            nextStage="S1"
            nextLesson=""
            heading="Where this idea goes next"
            intro="The Idea Screener is done. Building the actual lessons is the Curriculum Architect, and it runs five stages in a fixed order with a human approving each one."
            callout={
              <div className="rounded-2xl border-2 border-sky-500/40 bg-sky-400/10 px-5 py-4">
                <h3 className="text-sm font-semibold text-[#2B2419]">
                  Next up: S1, the domain plan
                </h3>
                <p className="mt-1.5 text-sm text-[#2B2419]/75">
                  &ldquo;{roadmap?.title ?? "Your idea"}&rdquo; has to become a project before S1
                  can run — that is what seeds S0 from your answers. S1 then picks the lead and
                  supporting domains, and stops at a hard gate for you to approve before S2
                  starts.
                </p>
                <p className="mt-2 text-xs text-[#2B2419]/55">
                  Nothing below the screener has run yet, so every Architect stage above is empty
                  by design, not by failure. Two things the fuller pipeline covers are missing
                  here entirely: choosing the system concept, and the parts-list and prototype
                  review that has to happen before anyone spends money.
                </p>
              </div>
            }
            onBack={() => setStage("screener")}
            backLabel="Back to the roadmap"
            onStartOver={startOver}
            startOverLabel="Screen another idea"
          />
        )}

        {view === "screener" && (
        <>
        <PickUpStrip />
        {bankError && (
          <div className="mb-4 flex items-center gap-2 rounded-xl border border-amber-400/30 bg-amber-400/10 px-4 py-3 text-sm text-amber-800">
            <WarningIcon className="h-4 w-4 shrink-0" />
            Couldn&rsquo;t load the intake questions ({bankError}) &mdash; screening without them.
          </div>
        )}

        <div className="flex-1 space-y-4 overflow-y-auto py-2">
          {messages.map((m, i) => {
            if (m.role === "user") {
              return (
                <div
                  key={i}
                  className="animate-fade-in ml-auto max-w-[80%] rounded-2xl rounded-br-md bg-gradient-to-br from-sky-500 to-indigo-500 px-4 py-2.5 text-sm text-white shadow-lg shadow-sky-500/10"
                >
                  {m.content}
                </div>
              );
            }
            return (
              <div
                key={i}
                className="animate-fade-in max-w-full rounded-2xl rounded-bl-md border border-[#6E5E42]/20 bg-white/50 px-5 py-4 shadow-xl shadow-[#5A4A2E]/10 backdrop-blur-sm"
              >
                {m.status === "classifying" && (
                  <div className="flex items-center gap-2 text-sm text-[#2B2419]/55">
                    <span className="flex gap-1">
                      <span className="h-1.5 w-1.5 animate-bounce rounded-full bg-sky-600 [animation-delay:-0.3s]" />
                      <span className="h-1.5 w-1.5 animate-bounce rounded-full bg-sky-600 [animation-delay:-0.15s]" />
                      <span className="h-1.5 w-1.5 animate-bounce rounded-full bg-sky-600" />
                    </span>
                    Figuring out how much guidance you need…
                  </div>
                )}
                {m.status === "classified" && (
                  <ClassificationCard classification={m.classification} />
                )}
                {m.status === "review-prompt" && (
                  <ReviewPromptForm
                    busy={busy}
                    onSubmit={(constraints) => handleReviewSubmit(m.curriculumText, constraints)}
                  />
                )}
                {m.status === "thinking" && (
                  <div className="flex items-center gap-2 text-sm text-[#2B2419]/55">
                    <span className="flex gap-1">
                      <span className="h-1.5 w-1.5 animate-bounce rounded-full bg-sky-600 [animation-delay:-0.3s]" />
                      <span className="h-1.5 w-1.5 animate-bounce rounded-full bg-sky-600 [animation-delay:-0.15s]" />
                      <span className="h-1.5 w-1.5 animate-bounce rounded-full bg-sky-600" />
                    </span>
                    Screening idea…
                  </div>
                )}
                {m.status === "error" && (
                  <div className="flex items-center gap-2 text-sm text-red-700">
                    <WarningIcon className="h-4 w-4 shrink-0" />
                    {m.content}
                  </div>
                )}
                {m.status === "done" && (
                  <AssessmentCard assessment={m.assessment} level={m.level} onShowParts={openPartsPanel} />
                )}
                {m.status === "review-done" && <ReviewCard review={m.review} />}
              </div>
            );
          })}
          {/* The interview continues in this same thread, directly below the
              assessment -- screening and roadmap-building are one conversation. */}
          {interviewStarting && (
            <div className="animate-fade-in max-w-full rounded-2xl rounded-bl-md border border-[#6E5E42]/20 bg-white/50 px-5 py-4 shadow-xl shadow-[#5A4A2E]/10 backdrop-blur-sm">
              <div className="flex items-center gap-2 text-sm text-[#2B2419]/55">
                <span className="flex gap-1">
                  <span className="h-1.5 w-1.5 animate-bounce rounded-full bg-emerald-600 [animation-delay:-0.3s]" />
                  <span className="h-1.5 w-1.5 animate-bounce rounded-full bg-emerald-600 [animation-delay:-0.15s]" />
                  <span className="h-1.5 w-1.5 animate-bounce rounded-full bg-emerald-600" />
                </span>
                Now let&rsquo;s fill in the gaps for your roadmap…
              </div>
            </div>
          )}
          {transcript.map((turn, i) =>
            turn.role === "prompter" ? (
              <div
                key={i}
                className="animate-fade-in ml-auto max-w-[80%] rounded-2xl rounded-br-md bg-gradient-to-br from-sky-500 to-indigo-500 px-4 py-2.5 text-sm text-white shadow-lg shadow-sky-500/10"
              >
                {turn.message}
              </div>
            ) : (
              <div
                key={i}
                className="animate-fade-in max-w-full rounded-2xl rounded-bl-md border border-[#6E5E42]/20 bg-white/50 px-5 py-4 text-sm text-[#2B2419]/90 shadow-xl shadow-[#5A4A2E]/10 backdrop-blur-sm"
              >
                {turn.message}
              </div>
            )
          )}
          {interviewBusy && (
            <div className="animate-fade-in max-w-full rounded-2xl rounded-bl-md border border-[#6E5E42]/20 bg-white/50 px-5 py-4 shadow-xl shadow-[#5A4A2E]/10 backdrop-blur-sm">
              <div className="flex items-center gap-2 text-sm text-[#2B2419]/55">
                <span className="flex gap-1">
                  <span className="h-1.5 w-1.5 animate-bounce rounded-full bg-sky-600 [animation-delay:-0.3s]" />
                  <span className="h-1.5 w-1.5 animate-bounce rounded-full bg-sky-600 [animation-delay:-0.15s]" />
                  <span className="h-1.5 w-1.5 animate-bounce rounded-full bg-sky-600" />
                </span>
                Thinking…
              </div>
            </div>
          )}
          {interviewStatus === "ready" && interviewIdea !== null && !interviewBusy && !roadmap && (
            <div className="animate-fade-in flex justify-center">
              <button
                type="button"
                onClick={handleGenerateRoadmap}
                disabled={roadmapBusy}
                className="inline-flex items-center gap-2 rounded-full bg-gradient-to-br from-emerald-400 to-sky-500 px-4 py-2 text-sm font-medium text-[#2B2419] shadow-lg shadow-emerald-500/20 transition-transform enabled:hover:scale-105 disabled:opacity-40"
              >
                {roadmapBusy ? "Generating roadmap…" : "Generate curriculum roadmap"}
              </button>
            </div>
          )}
          {roadmapError && (
            <div className="animate-fade-in flex items-center gap-2 rounded-xl border border-red-400/30 bg-red-400/10 px-4 py-3 text-sm text-red-700">
              <WarningIcon className="h-4 w-4 shrink-0" />
              {roadmapError}
            </div>
          )}
          {roadmap && (
            <div className="animate-fade-in max-w-full rounded-2xl border border-[#6E5E42]/20 bg-white/50 px-5 py-4 shadow-xl shadow-[#5A4A2E]/10 backdrop-blur-sm">
              <RoadmapView roadmap={roadmap} level={sessionLevel ?? undefined} onShowParts={openPartsPanel} />
            </div>
          )}
          {roadmap && (
            <div className="animate-fade-in flex justify-center">
              <button
                type="button"
                onClick={() => setStage("handoff")}
                className="inline-flex items-center gap-2 rounded-full bg-gradient-to-br from-emerald-400 to-sky-500 px-4 py-2 text-sm font-medium text-[#2B2419] shadow-lg shadow-emerald-500/20 transition-transform hover:scale-105"
              >
                See what runs next
                <span aria-hidden="true">&rarr;</span>
              </button>
            </div>
          )}
        </div>

        {suggestions.length > 0 && !interviewBusy && interviewStatus === "asking" && (
          <div className="animate-fade-in mt-4 flex flex-wrap gap-2">
            {suggestions.map((option) => (
              <button
                key={option}
                type="button"
                onClick={() => sendInterviewAnswer(option)}
                className="rounded-full border border-sky-400/40 bg-sky-400/10 px-4 py-2 text-sm text-sky-900 transition-colors hover:border-sky-300 hover:bg-sky-400/20"
              >
                {option}
              </button>
            ))}
          </div>
        )}

        {sessionLevel !== "level_3" && (
          <form
            onSubmit={handleInterviewSubmit}
            className="mt-4 flex items-center gap-2 rounded-full border border-[#6E5E42]/20 bg-white/45 p-1.5 pl-5 shadow-lg shadow-[#5A4A2E]/10 transition-colors focus-within:border-[#6E5E42]/40"
          >
            <input
              value={interviewInput}
              onChange={(e) => setInterviewInput(e.target.value)}
              placeholder={busy || interviewStarting ? "One moment…" : "Your answer…"}
              className="flex-1 bg-transparent py-2 text-sm text-[#2B2419] placeholder:text-[#2B2419]/45 outline-none"
              disabled={interviewBusy || interviewStarting || busy}
            />
            <button
              type="button"
              onClick={startOver}
              className="shrink-0 text-xs font-medium text-[#2B2419]/50 transition-colors hover:text-[#2B2419]/70"
            >
              Start over
            </button>
            <button
              type="submit"
              disabled={interviewBusy || interviewStarting || !interviewInput.trim()}
              aria-label="Send"
              className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full bg-gradient-to-br from-sky-400 to-indigo-500 text-white shadow-md shadow-sky-500/20 transition-transform enabled:hover:scale-105 disabled:opacity-30"
            >
              <SendIcon className="h-4 w-4" />
            </button>
          </form>
        )}
        </>
        )}
      </div>

      {partsPanelOpen && (
        <div
          onClick={() => setPartsPanelOpen(false)}
          className="animate-fade-in fixed inset-0 z-40 bg-[#2B2419]/35 backdrop-blur-sm"
        />
      )}
      <aside
        className={`fixed right-0 top-0 z-50 flex h-full w-full max-w-sm flex-col border-l border-[#6E5E42]/20 bg-[#F4ECDB]/95 shadow-2xl shadow-[#5A4A2E]/20 backdrop-blur-xl transition-transform duration-300 ease-out ${
          partsPanelOpen ? "translate-x-0" : "translate-x-full"
        }`}
      >
        <div className="flex items-center justify-between border-b border-[#6E5E42]/20 px-5 py-4">
          <div className="flex items-center gap-2">
            <CartIcon className="h-4 w-4 text-amber-700" />
            <h2 className="text-sm font-semibold text-[#2B2419]">Suggested parts</h2>
          </div>
          <button
            type="button"
            onClick={() => setPartsPanelOpen(false)}
            aria-label="Close"
            className="flex h-7 w-7 items-center justify-center rounded-full text-[#2B2419]/55 transition-colors hover:bg-white/65 hover:text-[#2B2419]"
          >
            <CloseIcon className="h-4 w-4" />
          </button>
        </div>
        <div className="flex-1 space-y-3 overflow-y-auto px-5 py-4">
          {partsPanelItems.map((part, i) => (
            <div key={i} className="rounded-xl border border-[#6E5E42]/20 bg-white/40 p-4">
              <p className="text-sm font-medium text-[#2B2419]">{part.name}</p>
              <p className="mt-1 text-xs leading-relaxed text-[#2B2419]/65">{part.note}</p>
              <a
                href={part.url}
                target="_blank"
                rel="noopener noreferrer"
                className="mt-3 inline-flex items-center gap-1.5 text-sm font-medium text-sky-700 transition-colors hover:text-sky-800"
              >
                View listing
                <ExternalLinkIcon className="h-3.5 w-3.5" />
              </a>
            </div>
          ))}
        </div>
      </aside>
    </div>
  );
}
