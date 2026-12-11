import type { components } from '../api/schema';

export type ChannelRank = components['schemas']['ChannelRank'];

/**
 * How a channel is coloured: calm for the policy's default, the alert for its strictest, and
 * raised in between (direction A, "calm to alert"). The tone comes from the channel's rank in
 * the policy it was decided under, never from its code (ADR 0010), and is never shown alone:
 * the channel's name always goes with it.
 */
export type Tone = 'calm' | 'raised' | 'alert' | 'unknown';

export function toneOf(rank: ChannelRank | null | undefined): Tone {
  if (!rank) {
    return 'unknown';
  }
  if (rank.rank <= 0) {
    return 'calm';
  }
  return rank.rank >= rank.highest ? 'alert' : 'raised';
}
