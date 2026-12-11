import type { components } from '../../api/schema';

type Schemas = components['schemas'];
export type DeclarationRead = Schemas['DeclarationOut'];
export type Instruction = Schemas['Instruction'];
export type DeclarationInspection = Schemas['DeclarationInspection'];
export type DeclarationVersion = Schemas['DeclarationVersion'];
