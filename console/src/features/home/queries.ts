import { useMutation, useQueries, useQuery, useQueryClient } from '@tanstack/react-query';
import { unwrap, unwrapPage } from '../../api/problems';
import { useApi, useSignedIn } from '../../auth/SessionProvider';

/** The waiting list shows this many at once; "start next" always serves the oldest anyway. */
export const WAITING_LIMIT = 50;
/** The most of one's own inspections in one status the home lists; it says how many there are. */
const DRAFTS_LIMIT = 200;
const DRAFT_STATUSES = ['open', 'paused', 'pending_external'] as const;

export const homeKeys = {
  all: (subject: string) => ['inspections', subject] as const,
  waiting: (subject: string) => ['inspections', subject, 'waiting'] as const,
  drafts: (subject: string, status: string) => ['inspections', subject, status] as const,
};

/** Declarations waiting for an inspection, oldest first, without reasons (ADR 0013). */
export function useWaiting() {
  const api = useApi();
  const { subject } = useSignedIn();
  return useQuery({
    queryKey: homeKeys.waiting(subject),
    queryFn: () =>
      unwrapPage(api.GET('/v1/inspections', { params: { query: { status: 'waiting', limit: WAITING_LIMIT } } })),
  });
}

/** The person's own inspections being drafted: open, paused or waiting for an outside result,
 * as the API lists them for their owner (`mine`). */
export function useMyDrafts() {
  const api = useApi();
  const { subject } = useSignedIn();
  return useQueries({
    queries: DRAFT_STATUSES.map((status) => ({
      queryKey: homeKeys.drafts(subject, status),
      queryFn: () =>
        unwrapPage(api.GET('/v1/inspections', { params: { query: { status, mine: true, limit: DRAFTS_LIMIT } } })),
    })),
    combine: (results) => ({
      items: results
        .flatMap((result) => result.data?.items ?? [])
        .sort((a, b) => (b.inspection?.updated_at ?? '').localeCompare(a.inspection?.updated_at ?? '')),
      total: results.reduce((sum, result) => sum + (result.data?.total ?? result.data?.items.length ?? 0), 0),
      isPending: results.some((result) => result.isPending),
      error: results.find((result) => result.isError)?.error ?? null,
      refetch: () => Promise.all(results.map((result) => result.refetch())),
    }),
  });
}

/** Open an inspection of the oldest declaration waiting at the person's office. */
export function useStartNext() {
  const api = useApi();
  const { subject } = useSignedIn();
  const queries = useQueryClient();
  return useMutation({
    mutationFn: () => unwrap(api.POST('/v1/inspections/next', {})),
    onSettled: () => queries.invalidateQueries({ queryKey: homeKeys.all(subject) }),
  });
}
