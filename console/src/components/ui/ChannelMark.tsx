import { toneOf, type ChannelRank } from '../../lib/channels';

/**
 * A channel: a square in the colour of its rank and, always beside it, its name. The colour is
 * never the only way to tell a channel (WCAG 1.4.1).
 */
export function ChannelMark({ rank, name }: { rank: ChannelRank | null | undefined; name: string }) {
  return (
    <span className={`channel channel--${toneOf(rank)}`}>
      <span className="channel__square" aria-hidden="true" />
      <span className="channel__name">{name}</span>
    </span>
  );
}
