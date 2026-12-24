'use client';
import { ArrowUp, Square } from 'lucide-react';
import type { ReactNode, Ref } from 'react';

import { Dropdown } from '@/components/dropdown';
import { Button } from '@/components/ui/button';

import { useSavedProviders } from '../hooks/useProviders';
import { useAskStore } from '../store/askStore';

/** The model asked first and the one asked if it fails. Both are remembered. */
export function useChosenModels() {
  const { providers, select } = useSavedProviders();
  const chosen = useAskStore();
  const known = (id: string) => providers.some((p) => p.id === id);
  const providerId = known(chosen.providerId) ? chosen.providerId : (providers[0]?.id ?? '');
  const fallbackId = known(chosen.fallbackId) && chosen.fallbackId !== providerId ? chosen.fallbackId : '';
  return { providers, select, providerId, fallbackId };
}

export function ModelPicker() {
  const { providers, providerId, fallbackId } = useChosenModels();
  const backups = providers.filter((p) => p.id !== providerId);
  if (providers.length === 0) return null;
  return (
    <>
      <Dropdown up quiet label="Model" className="max-w-48" value={providerId} onChange={(id) => useAskStore.setState({ providerId: id })} options={providers.map((p) => ({ value: p.id, label: p.name, hint: p.model }))} />
      {backups.length > 0 && (
        <Dropdown up quiet label="Backup model" className="max-w-48 max-sm:hidden" value={fallbackId} onChange={(id) => useAskStore.setState({ fallbackId: id })}
          options={[{ value: '', label: 'No backup', hint: 'Asked only if the first model fails' }, ...backups.map((p) => ({ value: p.id, label: `Backup: ${p.name}`, hint: p.model }))]} />
      )}
    </>
  );
}

interface Props {
  value: string;
  onChange: (value: string) => void;
  onSubmit: () => void;
  onStop?: () => void;
  busy?: boolean;
  disabled?: boolean;
  placeholder: string;
  inputRef?: Ref<HTMLTextAreaElement>;
  /** Choices shown under the text, such as the dataset and model. */
  children?: ReactNode;
}

export function Composer({ value, onChange, onSubmit, onStop, busy, disabled, placeholder, inputRef, children }: Props) {
  return (
    <form
      className="bg-card focus-within:border-ring focus-within:ring-ring/20 rounded-2xl border p-2.5 shadow-(--surface-shadow) transition-shadow focus-within:ring-3"
      onSubmit={(event) => { event.preventDefault(); if (value.trim() && !disabled && !busy) onSubmit(); }}
    >
      <textarea ref={inputRef} aria-label="Question" rows={1} maxLength={2000} value={value} placeholder={placeholder}
        className="placeholder:text-muted-foreground field-sizing-content max-h-40 min-h-10 w-full resize-none bg-transparent px-2 py-1.5 text-base outline-none"
        onChange={(event) => onChange(event.target.value)}
        onKeyDown={(event) => { if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing) { event.preventDefault(); event.currentTarget.form!.requestSubmit(); } }} />
      <div className="flex items-center gap-1">
        {children}
        {busy
          ? <Button type="button" variant="outline" size="icon" className="ms-auto rounded-full" aria-label="Stop" onClick={onStop}><Square className="fill-current" /></Button>
          : <Button type="submit" size="icon" className="ms-auto rounded-full" aria-label="Ask" disabled={disabled || !value.trim()}><ArrowUp /></Button>}
      </div>
    </form>
  );
}
