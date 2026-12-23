'use client';
import { Dropdown } from '@/components/dropdown';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { type FormEvent, useState } from 'react';

import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';

import { api, type Schemas } from '../api/client';
import { errorMessage } from '../api/errors';
import { useConnectionTest, useModels } from '../hooks/useProviders';
import { useProviderStore } from '../store/providerStore';
import { ErrorAlert } from './Page';
import { TestStatus } from './TestStatus';

const EMPTY = { name: '', model: '', apiKey: '', baseUrl: '' };

export function ProviderForm({ registry }: { registry: Schemas['ProviderRegistryResponse'] }) {
  const onServer = registry.key_storage_mode === 'server';
  const [providerId, setProviderId] = useState(registry.providers[0]?.id ?? '');
  const [fields, setFields] = useState(EMPTY);
  const spec = registry.providers.find((item) => item.id === providerId);
  const models = useModels(providerId);
  const test = useConnectionTest();
  const addLocal = useProviderStore((state) => state.add);
  const queryClient = useQueryClient();

  const values = () => ({
    provider: providerId,
    model: fields.model.trim(),
    apiKey: fields.apiKey.trim() || null,
    baseUrl: (spec?.supports_api_base && fields.baseUrl.trim()) || null,
  });

  const save = useMutation({
    gcTime: 0,
    mutationFn: async () => {
      const { apiKey, baseUrl, ...rest } = values();
      const name = fields.name.trim() || (spec?.display_name ?? providerId);
      if (!onServer) return addLocal({ ...rest, name, apiKey, baseUrl });
      await api.POST('/api/v1/providers/configs', {
        body: { ...rest, name, api_key: apiKey, base_url: baseUrl },
      });
      await queryClient.invalidateQueries({ queryKey: ['provider-configs'] });
    },
    onSuccess: () => {
      setFields(EMPTY);
      test.reset();
    },
  });

  function set(key: keyof typeof EMPTY, value: string) {
    setFields((current) => ({ ...current, [key]: value }));
    test.reset();
    save.reset();
  }

  function onSubmit(event: FormEvent) {
    event.preventDefault();
    save.mutate();
  }

  function runTest(form: HTMLFormElement) {
    if (!form.reportValidity()) return;
    const { apiKey, baseUrl, ...rest } = values();
    test.mutate({ ...rest, api_key: apiKey, api_base: baseUrl });
  }

  const field = (key: keyof typeof EMPTY, label: string, props: React.ComponentProps<'input'>) => (
    <div className="space-y-2">
      <Label htmlFor={key}>{label}</Label>
      <Input
        id={key}
        value={fields[key]}
        onChange={(event) => set(key, event.target.value)}
        {...props}
      />
    </div>
  );

  return (
    <form className="space-y-4" onSubmit={onSubmit}>
      <div className="grid gap-4 sm:grid-cols-2">
        <div className="space-y-2">
          <Label htmlFor="provider">Provider</Label>
          <Dropdown label="Provider" value={providerId} options={registry.providers.map((item) => ({ value: item.id, label: item.display_name }))}
            onChange={(id) => { setProviderId(id); setFields(EMPTY); test.reset(); save.reset(); }} />
        </div>
        {field('name', 'Name (optional)', { maxLength: 128 })}
        <div className="space-y-2">
          <Label htmlFor="model">Model</Label>
          <Dropdown label="Model" value={fields.model} onChange={(v) => set('model', v)} input={{ id: 'model', required: true, maxLength: 255, placeholder: 'Choose or type a model' }}
            options={(models.data?.models ?? []).map((m) => ({ value: m.id, label: m.id }))} />
        </div>
        {field('apiKey', spec?.requires_api_key ? 'API key' : 'API key (optional)', {
          type: 'password',
          autoComplete: 'off',
          required: spec?.requires_api_key,
        })}
        {spec?.supports_api_base &&
          field('baseUrl', 'Base URL', {
            type: 'url',
            required: spec.requires_api_base,
            placeholder: spec.default_api_base ?? 'https://example.com/v1',
          })}
      </div>
      {spec?.runs_locally && (
        <p className="text-muted-foreground text-sm">
          The backend makes the call, so localhost means the machine the backend runs on.
        </p>
      )}
      {save.isError && <ErrorAlert message={errorMessage(save.error)} />}
      <div className="flex flex-wrap gap-2">
        <Button
          type="button"
          variant="outline"
          disabled={test.isPending}
          onClick={(event) => runTest(event.currentTarget.form!)}
        >
          Test connection
        </Button>
        <Button type="submit" disabled={save.isPending}>
          Save provider
        </Button>
      </div>
      <TestStatus test={test} />
    </form>
  );
}
