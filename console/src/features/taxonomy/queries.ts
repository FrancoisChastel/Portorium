import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { ApiProblem, unwrap } from '../../api/problems';
import { useApi } from '../../auth/SessionProvider';
import type { TaxonomyDocument } from '../../lib/taxonomy';

const ALL = ['taxonomies'] as const;
const LIST_LIMIT = 200;

export const taxonomyKeys = {
  all: ALL,
  list: [...ALL, 'list'] as const,
  active: [...ALL, 'active'] as const,
  version: (version: number) => [...ALL, 'version', version] as const,
};

/** The active version, or null when none has been approved yet. */
export function useActiveTaxonomy() {
  const api = useApi();
  return useQuery({
    queryKey: taxonomyKeys.active,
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
  return useQuery({
    queryKey: taxonomyKeys.list,
    queryFn: () => unwrap(api.GET('/v1/taxonomies', { params: { query: { limit: LIST_LIMIT } } })),
  });
}

export function useTaxonomyVersion(version: number) {
  const api = useApi();
  return useQuery({
    queryKey: taxonomyKeys.version(version),
    queryFn: () => unwrap(api.GET('/v1/taxonomies/{version}', { params: { path: { version } } })),
  });
}

export function useCreateTaxonomy() {
  const api = useApi();
  const queries = useQueryClient();
  return useMutation({
    mutationFn: (document: TaxonomyDocument) => unwrap(api.POST('/v1/taxonomies', { body: document })),
    onSuccess: () => queries.invalidateQueries({ queryKey: taxonomyKeys.all }),
  });
}

export type Review = { readonly decision: 'approve' | 'reject'; readonly comment: string };

/** Approve or reject a draft. The API refuses it when the reviewer wrote the draft. */
export function useReviewTaxonomy(version: number) {
  const api = useApi();
  const queries = useQueryClient();
  return useMutation({
    mutationFn: ({ decision, comment }: Review) => {
      const path = { params: { path: { version } } };
      if (decision === 'reject') {
        return unwrap(api.POST('/v1/taxonomies/{version}/reject', { ...path, body: { comment } }));
      }
      return unwrap(
        api.POST('/v1/taxonomies/{version}/approve', { ...path, body: comment ? { comment } : null }),
      );
    },
    onSuccess: (reviewed) => {
      // Shown at once from the answer; the lists and the version in force are then refetched.
      queries.setQueryData(taxonomyKeys.version(version), reviewed);
      return queries.invalidateQueries({ queryKey: taxonomyKeys.all });
    },
  });
}
