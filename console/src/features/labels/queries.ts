import { useQuery } from '@tanstack/react-query';
import { useMemo } from 'react';
import { ApiProblem, unwrap } from '../../api/problems';
import { useApi, useCan, useSignedIn } from '../../auth/SessionProvider';
import { useI18n } from '../../i18n/I18nProvider';
import type { ChannelRank } from '../../lib/channels';
import { channelNamed, controlTypeNamed, headlineOf, nameOf, settingsWords, type Said } from '../../lib/wording';

/** Words change rarely: the settings and the services are read once in a while, not per page. */
const WORDS_STALE_MS = 5 * 60_000;
/**
 * Every part of a page reads the words. When they could not be read, a part that appears must not
 * ask again: each new reader would make them pending for a moment, and the page waits on them.
 * Codes are shown instead, until the next page.
 */
const WORDS_QUERY = { staleTime: WORDS_STALE_MS, retryOnMount: false } as const;

function useSettingsWords() {
  const api = useApi();
  const { subject } = useSignedIn();
  const allowed = useCan('settings:read');
  return useQuery({
    queryKey: ['settings', subject, 'active-words'],
    enabled: allowed,
    ...WORDS_QUERY,
    queryFn: async () => {
      try {
        return settingsWords((await unwrap(api.GET('/v1/settings/active'))).document);
      } catch (error) {
        if (error instanceof ApiProblem && error.status === 404) {
          return null;
        }
        throw error;
      }
    },
  });
}

function useServiceNames() {
  const api = useApi();
  const { subject } = useSignedIn();
  const allowed = useCan('plugins:read');
  return useQuery({
    queryKey: ['plugins', subject, 'names'],
    enabled: allowed,
    ...WORDS_QUERY,
    queryFn: async () => {
      const plugins = await unwrap(api.GET('/v1/plugins'));
      return new Map(
        plugins.map((plugin) => {
          const name = plugin.manifest.name;
          return [plugin.id, typeof name === 'string' && name.trim() !== '' ? name : plugin.id] as const;
        }),
      );
    },
  });
}

export interface Words {
  /** Whether the words have been read (or could not be): until then, codes would show. */
  readonly ready: boolean;
  readonly channel: (code: string) => Said;
  readonly controlType: (code: string) => Said;
  /** What to do, in one sentence, for an outcome. */
  readonly headline: (channel: string, controlType: string, rank: ChannelRank | null | undefined) => Said;
  readonly service: (pluginId: string) => string;
}

/**
 * The deployment's words for channels and control types, in the reader's language, and the
 * services' names. While they load, or when they cannot be read, codes are shown as they are.
 */
export function useWords(): Words {
  const { lang } = useI18n();
  const settings = useSettingsWords();
  const services = useServiceNames();
  const readsSettings = useCan('settings:read');
  const readsServices = useCan('plugins:read');
  const words = settings.data ?? null;
  const names = services.data;
  // A query that is not allowed never runs, and stays pending: it counts as settled.
  const ready = (!readsSettings || !settings.isPending) && (!readsServices || !services.isPending);
  return useMemo(
    () => ({
      ready,
      channel: (code) => nameOf(channelNamed(words, code, lang)),
      controlType: (code) => nameOf(controlTypeNamed(words, code, lang)),
      headline: (channel, controlType, rank) =>
        headlineOf(channelNamed(words, channel, lang), controlTypeNamed(words, controlType, lang), rank?.rank === 0),
      service: (pluginId) => names?.get(pluginId) ?? pluginId,
    }),
    [ready, words, names, lang],
  );
}
