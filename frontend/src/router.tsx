'use client';
import NextLink from 'next/link';
import { useParams as useNextParams } from 'next/navigation';
import type { ComponentProps } from 'react';

export function Link({ to, state: _state, ...props }: Omit<ComponentProps<typeof NextLink>, 'href'> & { to: string; state?: unknown }) {
  return <NextLink href={to} {...props} />;
}
export const useParams = () => useNextParams<Record<string, string>>();
export const useLocation = () => ({ state: null as unknown, pathname: '' });
