'use client';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { Database, Sheet, Table2 } from 'lucide-react';
import { useRouter } from 'next/navigation';
import { type FormEvent, useState } from 'react';

import { Button } from '@/components/ui/button';
import { Checkbox } from '@/components/ui/checkbox';
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle, DialogTrigger } from '@/components/ui/dialog';
import { Input } from '@/components/ui/input';
import { NativeSelect } from '@/components/ui/native-select';

import { api, type Schemas } from '../api/client';
import { errorMessage } from '../api/errors';
import { useLimits } from '../hooks/useBilling';
import { ErrorAlert } from './Page';
import { UpgradeNotice } from './UpgradeNotice';

type Kind = Schemas['DatabaseConnection']['kind'];
type TableInfo = Schemas['TableInfo'];
const PORTS: Record<Kind, string> = { postgresql: '5432', mysql: '3306' };

function useOpenNew() {
  const queryClient = useQueryClient();
  const router = useRouter();
  return (dataset: { id: string }) => {
    void queryClient.invalidateQueries({ queryKey: ['datasets'] });
    router.push(`/datasets/${dataset.id}`);
  };
}

function SheetForm() {
  const onSuccess = useOpenNew();
  const [url, setUrl] = useState('');
  const save = useMutation({
    mutationFn: async () => (await api.POST('/api/v1/connectors/google-sheets/import', { body: { url: url.trim() } })).data!,
    onSuccess,
  });
  return (
    <form className="space-y-4" onSubmit={(event) => { event.preventDefault(); save.mutate(); }}>
      <label className="block text-sm font-medium">Link to the sheet
        <Input className="mt-1" type="url" required placeholder="https://docs.google.com/spreadsheets/d/…" value={url} onChange={(event) => setUrl(event.target.value)} />
      </label>
      {save.isError && <ErrorAlert message={errorMessage(save.error)} />}
      <Button type="submit" disabled={save.isPending}>{save.isPending ? 'Importing…' : 'Import sheet'}</Button>
    </form>
  );
}

function DatabaseForm() {
  const onSuccess = useOpenNew();
  const [fields, setFields] = useState({ host: '', port: '', database: '', user: '', password: '' });
  const [kind, setKind] = useState<Kind>('postgresql');
  const [requireTls, setTls] = useState(false);
  const [search, setSearch] = useState('');
  const connection = (): Schemas['DatabaseConnection'] => ({
    kind, host: fields.host.trim(), port: fields.port ? Number(fields.port) : null, database: fields.database.trim(),
    user: fields.user, password: fields.password, require_tls: requireTls,
  });
  const tables = useMutation({
    gcTime: 0,
    mutationFn: async () => (await api.POST('/api/v1/connectors/database/tables', { body: connection() })).data!.tables,
  });
  const save = useMutation({
    gcTime: 0,
    mutationFn: async (table: TableInfo) =>
      (await api.POST('/api/v1/connectors/database/import', { body: { connection: connection(), schema_name: table.schema_name, table: table.name } })).data!,
    onSuccess,
  });

  const field = (key: keyof typeof fields, label: string, props: React.ComponentProps<'input'> = {}) => (
    <label className="block text-sm font-medium">{label}
      <Input className="mt-1" autoComplete="off" value={fields[key]} onChange={(event) => { setFields({ ...fields, [key]: event.target.value }); tables.reset(); save.reset(); }} {...props} />
    </label>
  );
  const shown = tables.data?.filter((t) => `${t.schema_name}.${t.name}`.toLowerCase().includes(search.trim().toLowerCase())) ?? [];

  return (
    <div className="space-y-4">
      <form className="space-y-4" onSubmit={(event: FormEvent) => { event.preventDefault(); save.reset(); tables.mutate(); }}>
        <div className="grid gap-3 sm:grid-cols-2">
          <label className="block text-sm font-medium">Type
            <NativeSelect className="mt-1 w-full" value={kind} onChange={(event) => { setKind(event.target.value as Kind); tables.reset(); }}>
              <option value="postgresql">PostgreSQL</option>
              <option value="mysql">MySQL or MariaDB</option>
            </NativeSelect>
          </label>
          {field('database', 'Database', { required: true, maxLength: 128 })}
          {field('host', 'Host', { required: true, maxLength: 253, placeholder: 'db.example.com' })}
          {field('port', 'Port', { type: 'number', min: 1, max: 65535, placeholder: PORTS[kind] })}
          {field('user', 'User', { required: true, maxLength: 128 })}
          {field('password', 'Password', { type: 'password', autoComplete: 'new-password' })}
        </div>
        <label className="flex items-center gap-2 text-sm"><Checkbox checked={requireTls} onCheckedChange={(on) => { setTls(on === true); tables.reset(); }} /> Refuse an unencrypted connection</label>
        {tables.isError && <ErrorAlert message={errorMessage(tables.error)} />}
        <Button type="submit" variant={tables.data ? 'outline' : 'default'} disabled={tables.isPending || save.isPending}>{tables.isPending ? 'Connecting…' : 'Show tables'}</Button>
      </form>
      {save.isError && <ErrorAlert message={errorMessage(save.error)} />}
      {tables.data && (
        <section className="space-y-2">
          <h3 className="text-sm font-semibold">Choose a table to copy</h3>
          {tables.data.length === 0 && <p className="text-muted-foreground text-sm">This user can see no tables.</p>}
          {tables.data.length > 8 && <Input type="search" aria-label="Search tables" placeholder="Search tables" value={search} onChange={(event) => setSearch(event.target.value)} />}
          <ul className="max-h-60 divide-y overflow-y-auto rounded-lg border">
            {shown.map((table) => (
              <li key={`${table.schema_name}.${table.name}`} className="flex items-center gap-2 px-3 py-2 text-sm">
                <Table2 className="text-muted-foreground size-4 shrink-0" />
                <span className="min-w-0 flex-1 wrap-break-word"><span className="text-muted-foreground">{table.schema_name}.</span>{table.name}{table.is_view && <span className="text-muted-foreground"> (view)</span>}</span>
                <Button size="sm" variant="outline" aria-label={`Import ${table.name}`} disabled={save.isPending} onClick={() => save.mutate(table)}>{save.isPending && save.variables === table ? 'Importing…' : 'Import'}</Button>
              </li>
            ))}
          </ul>
        </section>
      )}
    </div>
  );
}

/** Other ways to get data in than a file. */
export function ConnectSource() {
  const canImport = useLimits()?.database_import ?? true;
  return (
    <div className="flex flex-wrap items-center gap-2 lg:h-19">
      <span className="text-muted-foreground text-sm">Or import from</span>
      <Dialog>
        <DialogTrigger render={<Button variant="outline" />}><Sheet /> Google Sheets</DialogTrigger>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Import a Google Sheet</DialogTitle>
            <DialogDescription>In Google Sheets choose Share, then “Anyone with the link” as Viewer. The open tab is copied as it is now, and later changes are not followed.</DialogDescription>
          </DialogHeader>
          <SheetForm />
        </DialogContent>
      </Dialog>
      <Dialog>
        <DialogTrigger render={<Button variant="outline" />}><Database /> Database</DialogTrigger>
        <DialogContent className="max-h-[90dvh] overflow-y-auto sm:max-w-lg">
          <DialogHeader>
            <DialogTitle>Import a database table</DialogTitle>
            <DialogDescription>One table is copied over a read-only connection. The password is used once and not saved. The server makes the connection, so localhost means the machine it runs on.</DialogDescription>
          </DialogHeader>
          {canImport ? <DatabaseForm /> : <UpgradeNotice>Database import is part of Pro.</UpgradeNotice>}
        </DialogContent>
      </Dialog>
    </div>
  );
}
