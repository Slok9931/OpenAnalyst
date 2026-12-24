import type { Schemas } from '../api/client';

type Column = Pick<Schemas['ColumnProfile'], 'name' | 'semantic_type' | 'null_count' | 'distinct_count'>;

const words = (name: string) => name.replaceAll('_', ' ');

/** Up to four questions that fit the columns of a dataset. */
export function suggestQuestions(columns: Column[]): string[] {
  const of = (...types: string[]) => columns.filter((column) => types.includes(column.semantic_type));
  const [number] = [...of('currency'), ...of('numeric')];
  const [day] = of('datetime');
  // One value cannot be compared, and a great many do not fit a chart.
  const [group, second] = of('category').filter((c) => (c.distinct_count ?? 0) > 1 && (c.distinct_count ?? 0) <= 30);
  const gaps = columns.filter((column) => column.null_count > 0).sort((a, b) => b.null_count - a.null_count)[0];
  return [
    number && group && `Average ${words(number.name)} by ${words(group.name)}`,
    day && (number ? `Show ${words(number.name)} by month` : 'How many rows are there by month?'),
    (second ?? group) && `Which ${words((second ?? group).name)} appears most often?`,
    gaps && `Which rows have a missing ${words(gaps.name)}?`,
    'How many rows are there?',
  ].filter((question) => question !== undefined).slice(0, 4);
}
