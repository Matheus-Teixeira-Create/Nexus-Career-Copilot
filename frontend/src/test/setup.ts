import { afterEach } from 'vitest';
import { cleanup } from '@testing-library/react';

afterEach(() => {
  cleanup();
  document.cookie = 'csrf_token=; Max-Age=0; path=/';
});
