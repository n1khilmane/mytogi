import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen } from '@testing-library/react';

vi.mock('@/hooks/useApi', () => ({
  useContexts: () => ({ data: [{ id: 'ctx1', name: 'Fram Lab', type: 'project' }, { id: 'ctx2', name: 'OptiSupply OEM', type: 'deal' }] }),
  useOrgchart: () => ({ data: [{ name: 'Jenna Ramos', email: 'jenna@co.example' }] }),
}));

import { Composer } from './Composer';

afterEach(cleanup);

const setup = () => {
  const onCreate = vi.fn();
  render(<Composer placeholder="Add a commitment…" personLabel="Owed to" meName="Jordan" onCreate={onCreate} />);
  const type = (v: string) => {
    const input = screen.getByLabelText('Add a commitment…');
    fireEvent.change(input, { target: { value: v } });
    fireEvent.keyDown(input, { key: 'Enter' });
  };
  return { onCreate, type };
};

describe('Composer', () => {
  it('empty bar: Enter does nothing; "+" and More options open a blank commitment', () => {
    const { onCreate, type } = setup();
    type('');
    expect(onCreate).not.toHaveBeenCalled();
    fireEvent.click(screen.getByLabelText('New commitment'));
    fireEvent.click(screen.getByRole('button', { name: /More options/ }));
    expect(onCreate).toHaveBeenCalledTimes(2);
    expect(onCreate.mock.calls[0]).toEqual([{ title: '', area: undefined, initiative: undefined, person: undefined, dueDate: undefined }, true]);
  });

  it('Owed to: Me first, org chart pick', () => {
    const { onCreate, type } = setup();
    fireEvent.click(screen.getByTestId('chip-person'));
    expect(screen.getByText('Me')).toBeTruthy();
    fireEvent.click(screen.getByText('Jenna Ramos'));
    expect(screen.getByTestId('chip-person').textContent).toBe('Jenna Ramos');
    type('Send quote');
    expect(onCreate.mock.calls[0][0].person).toEqual({ name: 'Jenna Ramos', email: 'jenna@co.example', isMe: false });
  });

  it('Owed to: Enter on typed name adds a new person', () => {
    const { onCreate, type } = setup();
    fireEvent.click(screen.getByTestId('chip-person'));
    const box = screen.getByLabelText('Person');
    fireEvent.change(box, { target: { value: 'Dr. Meier' } });
    fireEvent.keyDown(box, { key: 'Enter' });
    type('Ask for PO');
    expect(onCreate.mock.calls[0][0].person).toEqual({ name: 'Dr. Meier', isMe: false });
  });

  it('Where: domain › existing initiative', () => {
    const { onCreate, type } = setup();
    fireEvent.click(screen.getByTestId('chip-where'));
    fireEvent.click(screen.getByText('Channel and Partnerships'));
    fireEvent.click(screen.getByText('OptiSupply OEM'));
    expect(screen.getByTestId('chip-where').textContent).toBe('Partnerships › OptiSupply OEM');
    type('Send forecast');
    expect(onCreate.mock.calls[0][0]).toMatchObject({ area: 'Channel and Partnerships', initiative: { id: 'ctx2', name: 'OptiSupply OEM' } });
  });

  it('Where: create a new initiative', () => {
    const { onCreate, type } = setup();
    fireEvent.click(screen.getByTestId('chip-where'));
    fireEvent.click(screen.getByText('People'));
    fireEvent.change(screen.getByLabelText('Initiative'), { target: { value: 'Rafael reference' } });
    fireEvent.click(screen.getByText('Create “Rafael reference” as a new initiative'));
    type('Write letter');
    expect(onCreate.mock.calls[0][0]).toMatchObject({ area: 'People', initiative: { id: null, name: 'Rafael reference' } });
  });
});
