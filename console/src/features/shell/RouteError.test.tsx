import { render, screen } from '@testing-library/react';
import { createMemoryRouter, RouterProvider } from 'react-router';
import { describe, expect, it, vi } from 'vitest';
import { Providers } from '../../providers';
import { RouteError } from './RouteError';

function Broken(): never {
  throw new Error('a bug');
}

describe('the route error boundary', () => {
  it('says in the person’s language that the page failed, and offers a way out', () => {
    vi.spyOn(console, 'error').mockImplementation(() => undefined);
    const router = createMemoryRouter([{ path: '/', element: <Broken />, errorElement: <RouteError /> }]);

    render(
      <Providers lang="fr" session={null}>
        <RouterProvider router={router} />
      </Providers>,
    );

    expect(screen.getByRole('alert')).toHaveTextContent('Cette page n');
    expect(screen.getByRole('button', { name: 'Recharger la page' })).toBeInTheDocument();
    expect(screen.queryByText('a bug')).not.toBeInTheDocument();
  });
});
