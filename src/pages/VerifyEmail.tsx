import { useEffect, useRef, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { authApi } from '@/lib/api';
import { Card, CardContent, CardDescription, CardFooter, CardHeader, CardTitle } from '@/components/ui/card';

type State = 'verifying' | 'done' | 'failed';

// Landing page for the link in the verification email (/verify-email?token=...). The token is
// redeemed with a POST so mail scanners that prefetch the link cannot use it up.
export default function VerifyEmail() {
  const [searchParams] = useSearchParams();
  const token = searchParams.get('token');
  const [state, setState] = useState<State>(token ? 'verifying' : 'failed');
  const started = useRef(false);

  useEffect(() => {
    if (!token || started.current) return; // StrictMode runs effects twice; the token is single use
    started.current = true;
    authApi.verifyEmail(token).then(() => setState('done'), () => setState('failed'));
  }, [token]);

  return (
    <div className="min-h-screen flex items-center justify-center bg-gradient-to-br from-togi-violet/10 via-background to-togi-sky/10 p-4">
      <Card className="w-full max-w-md">
        <CardHeader className="space-y-1">
          <CardTitle className="text-2xl text-center">Verify your email</CardTitle>
          <CardDescription className="text-center" role="status">
            {state === 'verifying' && 'Verifying...'}
            {state === 'done' && 'Your email is verified. You can sign in now.'}
            {state === 'failed' && 'This link is invalid or has expired. Sign in to request a new one.'}
          </CardDescription>
        </CardHeader>
        <CardContent />
        <CardFooter>
          <p className="text-sm text-center w-full">
            <Link to="/login" className="text-primary hover:underline">Go to sign in</Link>
          </p>
        </CardFooter>
      </Card>
    </div>
  );
}
