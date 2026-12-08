import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { ApiProblem, unwrap } from '../../api/problems';
import { useApi, useSession, useSignedIn } from '../../auth/SessionProvider';
import type { TaxonomyDocument } from '../../lib/taxonomy';

const LIST_LIMIT = 200;

/** Every key names the person, so one person's answers are never shown to the next. */
export const taxonomyKeys = {
  all: (subject: string) => ['taxonomies', subject] as const,
  list: (subject: string) => ['taxonomies', subject, 'list'] as const,
  active: (subject: string) => ['taxonomies', subject, 'active'] as const,
  version: (subject: string, version: number) => ['taxonomies', subject, 'version', version] as const,
};

/** What the console needs before sign-in: whether development sign-in is offered. */
export function useConsoleConfig() {
  const api = useApi();
  const { session } = useSession();
  return useQuery({
    queryKey: ['console-config', session?.subject ?? null],
    queryFn: () => unwrap(api.GET('/v1/console/config')),
    staleTime: Infinity,
  });
}

/** The active version, or null when none has been approved yet. */
export function useActiveTaxonomy() {
  const api = useApi();
  const { subject } = useSignedIn();
  return useQuery({
    queryKey: taxonomyKeys.active(subject),
    queryFn: async () => {
      try {
        return await unwrap(api.GET('/v1/taxonomies/active'));
      } catch (error) {
        if (error instanceof ApiProblem && error.status === 404) {
          return null;
        }
        throw error;
      }
    },
  });
}

/** Every version, newest first, as summaries with their fingerprint and counts. */
export function useTaxonomyList() {
  const api = useApi();
  const { subject } = useSignedIn();
  return useQuery({
    queryKey: taxonomyKeys.list(subject),
    queryFn: () => unwrap(api.GET('/v1/taxonomies', { params: { query: { limit: LIST_LIMIT } } })),
  });
}

export function useTaxonomyVersion(version: number) {
  const api = useApi();
  const { subject } = useSignedIn();
  return useQuery({
    queryKey: taxonomyKeys.version(subject, version),
    queryFn: () => unwrap(api.GET('/v1/taxonomies/{version}', { params: { path: { version } } })),
  });
}

export function useCreateTaxonomy() {
  const api = useApi();
  const { subject } = useSignedIn();
  const queries = useQueryClient();
  return useMutation({
    mutationFn: (document: TaxonomyDocument) => unwrap(api.POST('/v1/taxonomies', { body: document })),
    onSuccess: () => queries.invalidateQueries({ queryKey: taxonomyKeys.all(subject) }),
  });
}

/** Approve or reject a draft, or withdraw one's own draft (the API's rejection, by its author). */
export interface Review {
  readonly decision: 'approve' | 'reject' | 'withdraw';
  readonly comment: string;
}

export function useReviewTaxonomy(version: number) {
  const api = useApi();
  const { subject } = useSignedIn();
  const queries = useQueryClient();
  return useMutation({
    mutationFn: ({ decision, comment }: Review) => {
      const path = { params: { path: { version } } };
      if (decision === 'approve') {
        return unwrap(api.POST('/v1/taxonomies/{version}/approve', { ...path, body: comment ? { comment } : null }));
      }
      return unwrap(api.POST('/v1/taxonomies/{version}/reject', { ...path, body: { comment } }));
    },
    onSuccess: (reviewed) => {
      // Shown at once from the answer; the lists and the version in force are then refetched.
      queries.setQueryData(taxonomyKeys.version(subject, version), reviewed);
      return queries.invalidateQueries({ queryKey: taxonomyKeys.all(subject) });
    },
  });
}
