 'use client';
import { useEffect, useState } from 'react';
import { fetchDeployment } from '@/lib/api';
export function ConnectionStatus() {
  const [message, setMessage] = useState('Checking laptop backend...');
  useEffect(() => {
    let active = true;
    const refresh = () => fetchDeployment().then(s => active && setMessage(s.demo_mode ? 'Private demo: trusted fixtures only. Laptop and AI provider availability required.' : '')).catch(e => active && setMessage(e.message));
    void refresh(); const timer = setInterval(() => {void refresh();}, 15000);
    return () => {active = false; clearInterval(timer);};
  }, []);
  return message ? <p role="status" className="mb-4 p-3 border rounded text-sm">{message}</p> : null;
}
