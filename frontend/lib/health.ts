export interface ComponentHealth {
  ok: boolean;
  status: string;
  detail?: string;
  cli?: string;
  sdk?: string;
}

export function healthStatus(health: any, key: string): string {
  return health?.details?.[key]?.status ?? (health?.[key] === true ? 'Ready' : 'Unavailable');
}

export function healthDetail(health: any, key: string): string {
  const check = health?.details?.[key];
  return check ? [check.detail, check.cli && `CLI: ${check.cli}`, check.sdk && `SDK: ${check.sdk}`].filter(Boolean).join('; ') : '';
}
