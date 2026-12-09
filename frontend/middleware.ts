import { NextRequest, NextResponse } from 'next/server';
import { authorized, authConfigured, protectedDeployment } from './lib/server-auth';

export async function middleware(request: NextRequest) {
  if (protectedDeployment() && !authConfigured()) {
    return new NextResponse('Demo authentication is not configured.', {status: 503});
  }
  if (!await authorized(request.headers.get('authorization'))) {
    return new NextResponse('Sign in to the private AutoFix demo.', {
      status: 401, headers: {'WWW-Authenticate': 'Basic realm="AutoFix demo", charset="UTF-8"', 'Cache-Control': 'no-store'},
    });
  }
  const response = NextResponse.next();
  response.headers.set('X-Content-Type-Options', 'nosniff');
  response.headers.set('Referrer-Policy', 'no-referrer');
  response.headers.set('X-Frame-Options', 'DENY');
  response.headers.set('Cache-Control', 'no-store, no-transform');
  return response;
}

export const config = {matcher: ['/((?!_next/static|_next/image|favicon.ico).*)']};
