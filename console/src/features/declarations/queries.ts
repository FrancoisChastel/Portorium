import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { unwrap, unwrapPage } from '../../api/problems';
import { useApi, useSignedIn } from '../../auth/SessionProvider';
import { homeKeys } from '../home/queries';

/** Results the palette shows at once; the rest are reached by typing more of the number. */
export const SEARCH_LIMIT = 8;

/** Every key names the person, so one person's answers are never shown to the next. */
export const declarationKeys = {
  all: (subject: string) => ['declarations', subject] as const,
  one: (subject: string, id: string) => ['declarations', subject, 'one', id] as const,
  search: (subject: string, query: string) => ['declarations', subject, 'search', query] as const,
};

/** One declaration, as the caller may see it; `null` reads nothing. */
export function useDeclaration(id: string | null) {
  const api = useApi();
  const { subject } = useSignedIn();
  return useQuery({
    queryKey: declarationKeys.one(subject, id ?? ''),
    enabled: id !== null && id !== '',
    queryFn: () => unwrap(api.GET('/v1/declarations/{declaration_id}', { params: { path: { declaration_id: id ?? '' } } })),
  });
}

/** Declarations whose number starts with `query`; nothing is asked while it is empty. */
export function useDeclarationSearch(query: string) {
  const api = useApi();
  const { subject } = useSignedIn();
  return useQuery({
    queryKey: declarationKeys.search(subject, query),
    enabled: query !== '',
    placeholderData: keepPreviousData,
    queryFn: () => unwrapPage(api.GET('/v1/declarations', { params: { query: { q: query, limit: SEARCH_LIMIT } } })),
  });
}

/** Why an officer opens this declaration rather than the next one waiting (ADR 0013). */
export type OpeningReason = 'declarant_present' | 'urgent_cargo' | 'supervisor_instruction' | 'other';

export interface Opening {
  readonly decisionId: string;
  readonly reason: OpeningReason;
  readonly note: string | null;
}

/** Everything an inspection's opening or resuming changes: the declaration and the officer's lists. */
function useAfterInspectionChange() {
  const { subject } = useSignedIn();
  const queries = useQueryClient();
  return () =>
    Promise.all([
      queries.invalidateQueries({ queryKey: declarationKeys.all(subject) }),
      queries.invalidateQueries({ queryKey: homeKeys.all(subject) }),
    ]);
}

export function useOpenInspection() {
  const api = useApi();
  const changed = useAfterInspectionChange();
  return useMutation({
    mutationFn: ({ decisionId, reason, note }: Opening) =>
      unwrap(
        api.POST('/v1/decisions/{decision_id}/inspection', {
          params: { path: { decision_id: decisionId } },
          body: { reason, note },
        }),
      ),
    onSuccess: changed,
  });
}

/** Resume a paused inspection, or one waiting for an outside result, as its owner. */
export function useResumeInspection() {
  const api = useApi();
  const changed = useAfterInspectionChange();
  return useMutation({
    mutationFn: async (inspectionId: string) => {
      const path = { params: { path: { inspection_id: inspectionId } } };
      const current = await unwrap(api.GET('/v1/inspections/{inspection_id}', path));
      return unwrap(api.POST('/v1/inspections/{inspection_id}/resume', { ...path, body: { expected_sequence: current.sequence } }));
    },
    onSuccess: changed,
  });
}
