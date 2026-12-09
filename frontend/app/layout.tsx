import type { Metadata } from 'next';
import './globals.css';
import { ConnectionStatus } from '@/components/ConnectionStatus';
import { Sidebar } from '@/components/Sidebar';

export const metadata: Metadata = {
  title: 'AutoFix AI',
  description: 'Autonomous Python software repair agent',
};

export default function RootLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return (
    <html lang="en" suppressHydrationWarning>
      <body className="min-h-screen bg-background font-sans antialiased">
        <div className="flex h-screen overflow-hidden">
          <Sidebar />
          <main className="flex-1 overflow-auto p-6">
            <ConnectionStatus />
            {children}
          </main>
        </div>
      </body>
    </html>
  );
}