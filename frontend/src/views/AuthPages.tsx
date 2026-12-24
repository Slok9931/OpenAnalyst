'use client';
import { useMutation, useQuery } from '@tanstack/react-query';
import { Eye, EyeOff, LoaderCircle, Lock, Mail, Play } from 'lucide-react';
import { useRouter } from 'next/navigation';
import { type FormEvent, useEffect, useState } from 'react';
import { Link, useLocation } from '@/src/router';

import { Button, buttonVariants } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';

import { api } from '../api/client';
import { errorMessage } from '../api/errors';
import { Logo } from '@/components/brand';
import { Preview } from '@/components/preview';
import { ErrorAlert } from '../components/Page';

const Brand = () => (
  <Link to="/" className="flex items-center gap-2 text-lg font-bold">
    <Logo className="w-11" />
    OpenAnalyst
  </Link>
);
import { useAuthStore } from '../store/authStore';
import { useProviderStore } from '../store/providerStore';

// Only for looking around on your own machine. See backend/demo.
const DEMO = process.env.NEXT_PUBLIC_DEMO_LOGIN === '1';
const DEMO_ACCOUNT = { email: 'demo@example.com', password: 'demo-password' };

function addDemoModels() {
  const { items, add } = useProviderStore.getState();
  if (items.length > 0) return;
  for (const [name, model] of [['Demo analyst', 'demo-analyst'], ['Demo quick', 'demo-quick']]) {
    add({ name, model, provider: 'openai_compatible', apiKey: null, baseUrl: 'http://127.0.0.1:8020/v1' });
  }
}

function addDemoMode() {
  useProviderStore.setState({ items: [] });
  useProviderStore.getState().add({ name: 'Demo', provider: 'demo', model: 'demo-analyst', apiKey: null, baseUrl: null });
}

const ICON = 'text-muted-foreground absolute top-1/2 left-3 size-4 -translate-y-1/2';

function AuthForm({ mode }: { mode: 'login' | 'register' }) {
  const setTokens = useAuthStore((state) => state.setTokens);
  const signedIn = useAuthStore((state) => state.tokens !== null);
  const router = useRouter();
  useEffect(() => { if (signedIn) router.replace('/home'); }, [signedIn, router]);
  const { state } = useLocation();
  const isLogin = mode === 'login';
  const [show, setShow] = useState(false);

  const submit = useMutation({
    mutationFn: async (body: { email: string; password: string }) => {
      // Two calls, because their success codes differ and the types cannot be merged.
      const { data } = isLogin
        ? await api.POST('/api/v1/auth/login', { body })
        : await api.POST('/api/v1/auth/register', { body });
      return data!;
    },
    onSuccess: (data, { email }) => {
      if (DEMO && email === DEMO_ACCOUNT.email) addDemoModels();
      setTokens({ accessToken: data.access_token, refreshToken: data.refresh_token });
    },
  });

  const options = useQuery({
    queryKey: ['sign-in-options'],
    queryFn: async ({ signal }) => (await api.GET('/api/v1/auth/options', { signal })).data!,
  }).data;
  const demo = useMutation({
    mutationFn: async () => (await api.POST('/api/v1/demo')).data!,
    onSuccess: (data) => {
      addDemoMode();
      setTokens({ accessToken: data.access_token, refreshToken: data.refresh_token });
    },
  });

  function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    submit.mutate({ email: String(form.get('email')), password: String(form.get('password')) });
  }

  const title = isLogin ? 'Sign in' : 'Create account';

  return (
    <main className="grid min-h-svh bg-background lg:grid-cols-2">
      <aside className="relative hidden flex-col justify-between gap-10 overflow-hidden bg-auth-panel p-12 text-auth-panel-foreground lg:flex">
        <Logo className="pointer-events-none absolute inset-e-48 -bottom-24 w-3xl text-white/5" />
        <Brand />
        <div className="relative mx-auto w-full max-w-md space-y-8">
          <p className="text-4xl leading-tight font-bold tracking-tight">Answers you can check.</p>
          <Preview />
        </div>
        <p className="relative text-sm opacity-75">Your AI data analyst.</p>
      </aside>
      <div className="flex items-center justify-center p-6">
        <div className="w-full max-w-sm space-y-7">
          <div className="lg:hidden"><Brand /></div>
          <header className="space-y-2">
            <h1 className="text-3xl font-bold tracking-tight">{title}</h1>
            <p className="text-muted-foreground">
              {isLogin ? 'Enter your email and password.' : 'Use 8 to 72 characters for your password.'}
            </p>
          </header>
          <form className="space-y-4" onSubmit={onSubmit}>
            <div className="space-y-2">
              <Label htmlFor="email">Email</Label>
              <div className="relative">
                <Mail className={ICON} />
                <Input id="email" name="email" type="email" autoComplete="email" className="bg-card h-11 pl-9" required />
              </div>
            </div>
            <div className="space-y-2">
              <Label htmlFor="password">Password</Label>
              <div className="relative">
                <Lock className={ICON} />
                <Input
                  id="password"
                  name="password"
                  type={show ? 'text' : 'password'}
                  autoComplete={isLogin ? 'current-password' : 'new-password'}
                  className="bg-card h-11 px-9"
                  minLength={8}
                  maxLength={72}
                  required
                />
                <button
                  type="button"
                  aria-label="Show password"
                  aria-pressed={show}
                  className="text-muted-foreground hover:text-foreground focus-visible:ring-ring/50 absolute top-1/2 right-1.5 -translate-y-1/2 rounded-md p-2 outline-none focus-visible:ring-3"
                  onClick={() => setShow(!show)}
                >
                  {show ? <EyeOff className="size-4" /> : <Eye className="size-4" />}
                </button>
              </div>
            </div>
            {submit.isError && <ErrorAlert message={errorMessage(submit.error)} />}
            <Button type="submit" size="lg" className="h-11 w-full" disabled={submit.isPending}>
              {submit.isPending && <LoaderCircle className="animate-spin" />}
              {title}
            </Button>
          </form>
          {DEMO && isLogin && (
            <Button variant="outline" size="lg" className="h-11 w-full" disabled={submit.isPending} onClick={() => submit.mutate(DEMO_ACCOUNT)}>Open the demo account</Button>
          )}
          {options?.demo && (
            <div className="space-y-2">
              {demo.isError && <ErrorAlert message={errorMessage(demo.error)} />}
              <Button variant="outline" size="lg" className="h-11 w-full" disabled={demo.isPending} onClick={() => demo.mutate()}>
                {demo.isPending ? <LoaderCircle className="animate-spin" /> : <Play />} Try the demo
              </Button>
              <p className="text-muted-foreground text-center text-sm">Made-up data. No account or key needed.</p>
            </div>
          )}
          {!(isLogin && options?.registration === false) && (
            <Link to={isLogin ? '/register' : '/login'} state={state} className={buttonVariants({variant: "link", className: "px-0"})}>
              {isLogin ? 'Create an account' : 'I already have an account'}
            </Link>
          )}
        </div>
      </div>
    </main>
  );
}

// Separate keys, so typed values and errors do not carry over between the two pages.
export const LoginPage = () => <AuthForm key="login" mode="login" />;
export const RegisterPage = () => <AuthForm key="register" mode="register" />;
