import type { ModelEntry, PrivacySettings } from "../types";

export function humanizeAccessStatus(status: string): {
  label: string;
  tone: "ready" | "warning" | "muted";
} {
  switch (status) {
    case "FREE_AVAILABLE":
      return { label: "Free Ready", tone: "ready" };
    case "PAID_CONFIGURED":
      return { label: "Paid Ready", tone: "ready" };
    case "UNVERIFIED":
      return { label: "Unverified", tone: "warning" };
    case "FREE_QUOTA_EXHAUSTED":
      return { label: "Quota Reached", tone: "warning" };
    case "PAID_REQUIRED":
      return { label: "Paid Required", tone: "muted" };
    case "AUTH_FAILED":
      return { label: "Auth Error", tone: "warning" };
    case "REGION_UNAVAILABLE":
      return { label: "Unavailable", tone: "muted" };
    case "UNCONFIGURED":
    default:
      return { label: "Needs Key", tone: "muted" };
  }
}

export function isModelSendable(
  model: ModelEntry | undefined,
  privacy: PrivacySettings
): boolean {
  if (!model) return false;
  if (model.access_status === "FREE_AVAILABLE") return model.free_tier_eligible;
  if (model.access_status === "PAID_CONFIGURED") return privacy.allow_paid_requests;
  if (model.access_status === "UNVERIFIED") {
    return model.free_tier_eligible && privacy.allow_unverified_free;
  }
  return false;
}

export function getModelDisplayStatus(
  model: ModelEntry | undefined,
  privacy: PrivacySettings
): { label: string; tone: "ready" | "warning" | "muted"; sendable: boolean } {
  if (!model) {
    return { label: "Needs Key", tone: "muted", sendable: false };
  }
  if (model.access_status === "FREE_AVAILABLE") {
    return { label: "Free Ready", tone: "ready", sendable: true };
  }
  if (model.access_status === "PAID_CONFIGURED") {
    return privacy.allow_paid_requests
      ? { label: "Paid Ready", tone: "ready", sendable: true }
      : { label: "Enable Paid", tone: "warning", sendable: false };
  }
  if (model.access_status === "UNVERIFIED") {
    if (model.free_tier_eligible && privacy.allow_unverified_free) {
      return { label: "Free Ready", tone: "ready", sendable: true };
    }
    return { label: "Unverified", tone: "warning", sendable: false };
  }
  const base = humanizeAccessStatus(model.access_status);
  return { ...base, sendable: false };
}
