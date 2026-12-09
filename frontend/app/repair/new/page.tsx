'use client';

import { JobForm } from '@/components/JobForm';
import { ArrowLeft } from 'lucide-react';
import Link from 'next/link';

export default function NewRepairPage() {
  return (
    <div className="max-w-3xl mx-auto space-y-6">
      <div className="flex items-center gap-4">
        <Link href="/" className="p-2 hover:bg-muted rounded-lg transition-colors">
          <ArrowLeft className="h-5 w-5" />
        </Link>
        <div>
          <h1 className="text-2xl font-bold">New Repair Job</h1>
          <p className="text-muted-foreground">Submit a GitHub repository and bug description for autonomous repair</p>
        </div>
      </div>

      <div className="card p-6">
        <JobForm />
      </div>
    </div>
  );
}