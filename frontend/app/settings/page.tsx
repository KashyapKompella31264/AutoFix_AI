'use client';

import { useEffect, useState } from 'react';
import { fetchHealth } from '@/lib/api';
import { cn } from '@/lib/utils';
import { healthStatus, healthDetail } from '@/lib/health';
import { Cpu, HardDrive, MemoryStick, Wifi, Key, Database, FlaskConical, Save, Loader2 } from 'lucide-react';

export default function SettingsPage() {
  const [health, setHealth] = useState<any>(null);
  const [healthError, setHealthError] = useState<string | null>(null);
  useEffect(() => {
    fetchHealth().then(setHealth).catch(error => setHealthError(error.message));
  }, []);

  return (
    <div className="max-w-3xl mx-auto space-y-6">
      <div>
        <h1 className="text-2xl font-bold">Settings</h1>
        <p className="text-muted-foreground">System configuration and status</p>
      </div>

      {/* System Health */}
      <section className="card p-6">
        <h2 className="text-lg font-semibold mb-4 flex items-center gap-2">
          <Cpu className="h-5 w-5" /> System Health
        </h2>
        {healthError && <p role="alert">System health unavailable: {healthError}</p>}
        {health && (
          <div className="grid gap-4 md:grid-cols-2 lg:grid-cols-3">
            {[
              { key: 'python', label: 'Python', icon: <Cpu className="h-4 w-4" /> },
              { key: 'git', label: 'Git', icon: <FlaskConical className="h-4 w-4" /> },
              { key: 'docker', label: 'Docker', icon: <Database className="h-4 w-4" /> },
              { key: 'gemini', label: 'Gemini API', icon: <Key className="h-4 w-4" /> },
              { key: 'mlflow', label: 'MLflow (Databricks)', icon: <Wifi className="h-4 w-4" /> },
              { key: 'sandbox_image', label: 'Sandbox Image', icon: <HardDrive className="h-4 w-4" /> },
            ].map((item) => (
              <div key={item.key} className="flex items-center gap-3 p-3 rounded-lg border border-border">
                <div className={cn('p-2 rounded-lg', health[item.key] ? 'bg-green-100 text-green-600' : 'bg-red-100 text-red-600')}>
                  {item.icon}
                </div>
                <div>
                  <p className="font-medium">{item.label}</p>
                  <p className="text-sm text-muted-foreground">{healthStatus(health, item.key)}</p>
                  <p className="text-xs text-muted-foreground break-words">{healthDetail(health, item.key)}</p>
                </div>
              </div>
            ))}
          </div>
        )}
      </section>

      {/* Agent Configuration */}
      <section className="card p-6">
        <h2 className="text-lg font-semibold mb-4 flex items-center gap-2">
          <FlaskConical className="h-5 w-5" /> Agent Configuration
        </h2>
        <p className="text-sm text-muted-foreground mb-4">
          These settings are read from environment variables. Update <code>.env</code> and restart the backend to change them.
        </p>

        {health?.config ? (
        <div className="space-y-4">
          <ConfigRow label="Max Concurrent Jobs" value={health?.config?.max_concurrent_jobs ?? 'Unavailable'} icon={<Cpu className="h-4 w-4" />} />
          <ConfigRow label="Max Repair Attempts" value={health?.config?.max_repair_attempts ?? 'Unavailable'} icon={<FlaskConical className="h-4 w-4" />} />
          <ConfigRow label="Max Tool Calls" value={health?.config?.max_tool_calls ?? 'Unavailable'} icon={<Wifi className="h-4 w-4" />} />
          <ConfigRow label="Max LLM Calls" value={health?.config?.max_llm_calls ?? 'Unavailable'} icon={<Key className="h-4 w-4" />} />
          <ConfigRow label="Job Timeout" value={`${health?.config?.job_timeout_seconds || 600}s`} icon={<Cpu className="h-4 w-4" />} />
          <ConfigRow label="Test Timeout" value={`${health?.config?.test_timeout_seconds || 120}s`} icon={<FlaskConical className="h-4 w-4" />} />
          <ConfigRow label="Sandbox Memory" value={health?.config?.sandbox_memory || '2g'} icon={<MemoryStick className="h-4 w-4" />} />
          <ConfigRow label="Sandbox CPUs" value={health?.config?.sandbox_cpus || 2} icon={<Cpu className="h-4 w-4" />} />
          <ConfigRow label="Gemini Model" value={health?.config?.gemini_model ?? 'Unavailable'} icon={<Key className="h-4 w-4" />} />
          <ConfigRow label="MLflow Enabled" value={health?.config?.mlflow_enabled ? 'Yes' : 'No'} icon={<Wifi className="h-4 w-4" />} />
        </div>
        ) : <p>Configuration unavailable.</p>}
      </section>

      {/* Environment Variables */}
      <section className="card p-6">
        <h2 className="text-lg font-semibold mb-4 flex items-center gap-2">
          <Key className="h-5 w-5" /> Required Environment Variables
        </h2>
        <div className="space-y-2 text-sm">
          <EnvVarRow name="GEMINI_API_KEY" description="Gemini API key from Google AI Studio" required />
          <EnvVarRow name="GEMINI_MODEL" description="Model to use (gemini-1.5-flash, gemini-1.5-pro, gemini-2.0-flash-exp)" required />
          <EnvVarRow name="DATABRICKS_HOST" description="Databricks workspace URL (e.g., https://dbc-xxxx.cloud.databricks.com)" required={false} />
          <EnvVarRow name="DATABRICKS_TOKEN" description="Databricks PAT with 'mlflow' scope" required={false} />
          <EnvVarRow name="MLFLOW_EXPERIMENT_ID" description="Numeric experiment ID from Databricks UI" required={false} />
          <EnvVarRow name="MLFLOW_ENABLED" description="Set to 'false' to disable MLflow tracking" required={false} />
        </div>
      </section>

      <p className="text-sm text-muted-foreground">Configuration is read only here. Update your environment settings and restart the backend to apply changes.</p>
    </div>
  );
}

function ConfigRow({ label, value, icon }: { label: string; value: string | number; icon: React.ReactNode }) {
  return (
    <div className="flex items-center justify-between p-3 bg-muted/50 rounded-lg">
      <div className="flex items-center gap-3">
        <div className="p-2 bg-background rounded-lg border border-border">{icon}</div>
        <span className="font-medium">{label}</span>
      </div>
      <code className="font-mono text-sm bg-background px-2 py-1 rounded border border-border">{value}</code>
    </div>
  );
}

function EnvVarRow({ name, description, required }: { name: string; description: string; required: boolean }) {
  return (
    <div className="flex items-center gap-3 p-2 rounded-lg hover:bg-muted/50">
      <code className="font-mono text-sm px-2 py-1 bg-background rounded border border-border min-w-[200px]">{name}</code>
      <span className="text-sm text-muted-foreground flex-1">{description}</span>
      {required && <span className="px-2 py-0.5 text-xs bg-red-100 text-red-700 rounded">Required</span>}
    </div>
  );
}