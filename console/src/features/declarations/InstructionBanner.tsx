import type { ReactNode } from 'react';
import { ChannelMark } from '../../components/ui/ChannelMark';
import { Icon } from '../../components/ui/Icon';
import { useI18n } from '../../i18n/I18nProvider';
import { toneOf } from '../../lib/channels';
import { useWords } from '../labels/queries';
import type { Instruction } from './types';

/**
 * What to do, before anything else (principle "say what to do, then why"): the instruction in
 * the deployment's words, the channel and the control beneath it, and the one action of the
 * screen.
 */
export function InstructionBanner({ instruction, points, action }: { instruction: Instruction; points: number; action: ReactNode }) {
  const { t, tp } = useI18n();
  const words = useWords();
  const tone = toneOf(instruction.channel_rank);
  const releases = instruction.channel_rank?.rank === 0;
  return (
    <section className={`instruction instruction--${tone}`} aria-labelledby="instruction-heading">
      <span className="instruction__icon" aria-hidden="true">
        <Icon name={releases ? 'check' : 'shield'} />
      </span>
      <div className="instruction__text">
        <p className="label">{t('instruction.label')}</p>
        <h2 className="instruction__do" id="instruction-heading">
          {words.headline(instruction.channel, instruction.control_type, instruction.channel_rank)}
        </h2>
        <p className="instruction__how">
          <ChannelMark rank={instruction.channel_rank} name={words.channel(instruction.channel).name} />
          <span>{words.controlType(instruction.control_type).name}</span>
          {points > 0 ? <span>{tp('instruction.points', points)}</span> : null}
        </p>
      </div>
      {action ? <div className="instruction__action">{action}</div> : null}
    </section>
  );
}
