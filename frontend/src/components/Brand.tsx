import { ChartColumn } from 'lucide-react';
import { Link } from 'react-router';

export function Brand() {
  return (
    <Link to="/" className="flex items-center gap-2 font-semibold">
      <span className="bg-primary text-primary-foreground grid size-7 place-items-center rounded-md">
        <ChartColumn className="size-4" />
      </span>
      OpenAnalyst
    </Link>
  );
}
