import { DemoRestrictedButton, isDemoMode } from '@/components/demo/DemoRestricted';
import { Label } from '@/components/ui/label';
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select';
import type { ProcurementCategory } from '@/features/documents/types';
import type { State } from '@/features/review/types';

export function TargetDiscovery({
  state,
  executionId,
  discovery,
  selectedTarget,
  discoverDisabled,
  discoveryFailed,
  applyError,
  inputsDisabled,
  onDiscover,
  onSelectTarget,
}: {
  state: State;
  executionId: string;
  discovery: string[] | undefined;
  selectedTarget: string;
  discoverDisabled: boolean;
  discoveryFailed: boolean;
  applyError: string;
  inputsDisabled: boolean;
  onDiscover: () => void;
  onSelectTarget: (id: string) => void;
}) {
  return (
    <div className="space-y-2">
      <DemoRestrictedButton
        type="button"
        variant="outline"
        disabled={discoverDisabled}
        onClick={onDiscover}
      >
        Find server-matched targets
      </DemoRestrictedButton>
      {discoveryFailed && <p role="alert">{applyError}</p>}
      {discovery && (
        <fieldset className="space-y-2">
          <legend>Server-matched target</legend>
          {discovery.length === 0 ? (
            <p>No server-matched target exists.</p>
          ) : (
            discovery.map((id) => {
              const req = state.requirements.find((item) => item.id === id);
              return req ? (
                <label key={id} className="flex items-start gap-2">
                  <input
                    type="radio"
                    name={`target-${executionId}`}
                    checked={selectedTarget === id}
                    disabled={inputsDisabled || isDemoMode()}
                    onChange={() => onSelectTarget(id)}
                  />
                  <span>
                    {req.name} <span className="font-mono text-xs break-all">{id}</span>
                  </span>
                </label>
              ) : (
                <p key={id} className="break-all">
                  Server target {id} is not in the selected state.
                </p>
              );
            })
          )}
        </fieldset>
      )}
    </div>
  );
}

export function CategorySelect({
  executionId,
  categoryChoice,
  disabled,
  onCategoryChange,
}: {
  executionId: string;
  categoryChoice: string;
  disabled: boolean;
  onCategoryChange: (category: string) => void;
}) {
  return (
    <div className="space-y-1">
      <Label id={`amendment-category-label-${executionId}`}>
        Requirement category — human decision, distinct from accepting the proposed value
      </Label>
      <Select
        value={categoryChoice || 'omit'}
        onValueChange={(value) => onCategoryChange(value === 'omit' ? '' : value)}
        disabled={disabled}
      >
        <SelectTrigger
          id={`amendment-category-${executionId}`}
          aria-labelledby={`amendment-category-label-${executionId}`}
        >
          <SelectValue />
        </SelectTrigger>
        <SelectContent>
          <SelectItem value="omit">No category decision</SelectItem>
          <SelectItem value="unknown">Category unknown</SelectItem>
          {(
            [
              'tender_metadata',
              'date',
              'eligibility',
              'mandatory_requirement',
              'submission_document',
              'submission_instruction',
              'evaluation_criterion',
              'financial_requirement',
              'insurance_requirement',
              'bonding_requirement',
              'amendment_instruction',
              'other_requirement',
            ] as ProcurementCategory[]
          ).map((category) => (
            <SelectItem key={category} value={category}>
              {category}
            </SelectItem>
          ))}
        </SelectContent>
      </Select>
    </div>
  );
}
