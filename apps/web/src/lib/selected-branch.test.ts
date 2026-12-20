import { describe, expect, it } from 'vitest';

import {
  BRANCH_NAME_STORAGE_KEY,
  BRANCH_STORAGE_KEY,
  readStoredBranchId,
  readStoredBranchName,
  resolveSelectedBranch,
  writeStoredBranchId,
  writeStoredBranchName,
  type BranchStorage,
} from './selected-branch';

const A = { id: 'a', name: 'العاشر' };
const B = { id: 'b', name: 'الزقازيق' };

function stubStorage(initial: Record<string, string> = {}): BranchStorage & {
  data: Record<string, string>;
} {
  const data: Record<string, string> = { ...initial };
  return {
    data,
    getItem: (key) => (key in data ? (data[key] as string) : null),
    setItem: (key, value) => {
      data[key] = value;
    },
    removeItem: (key) => {
      delete data[key];
    },
  };
}

describe('resolveSelectedBranch', () => {
  it('returns the remembered branch while it is still available', () => {
    expect(resolveSelectedBranch([A, B], 'b')).toEqual(B);
  });

  it('falls back to the first branch when nothing is remembered', () => {
    expect(resolveSelectedBranch([A, B], null)).toEqual(A);
  });

  it('falls back when the remembered branch is gone (deleted or revoked)', () => {
    expect(resolveSelectedBranch([A, B], 'deleted-branch')).toEqual(A);
  });

  it('returns null when the caller has no branches at all', () => {
    expect(resolveSelectedBranch([], 'b')).toBeNull();
  });

  it('ignores blank and whitespace-only stored ids', () => {
    expect(resolveSelectedBranch([A, B], '   ')).toEqual(A);
  });

  it('trims a stored id before matching', () => {
    expect(resolveSelectedBranch([A, B], ' b ')).toEqual(B);
  });

  it('is not fooled by an id that merely starts with a real one', () => {
    expect(resolveSelectedBranch([A, B], 'a-other')).toEqual(A);
  });
});

describe('readStoredBranchId / writeStoredBranchId', () => {
  it('round-trips a branch id', () => {
    const storage = stubStorage();
    writeStoredBranchId(storage, 'b');
    expect(storage.data[BRANCH_STORAGE_KEY]).toBe('b');
    expect(readStoredBranchId(storage)).toBe('b');
  });

  it('forgets the branch when given null', () => {
    const storage = stubStorage({ [BRANCH_STORAGE_KEY]: 'b' });
    writeStoredBranchId(storage, null);
    expect(readStoredBranchId(storage)).toBeNull();
  });

  it('treats unreadable storage as nothing remembered', () => {
    const exploding: BranchStorage = {
      getItem: () => {
        throw new Error('denied');
      },
      setItem: () => undefined,
      removeItem: () => undefined,
    };
    expect(readStoredBranchId(exploding)).toBeNull();
    expect(() => writeStoredBranchId(exploding, 'a')).not.toThrow();
  });

  it('survives having no storage at all (server render)', () => {
    expect(readStoredBranchId(null)).toBeNull();
    expect(() => writeStoredBranchId(undefined, 'a')).not.toThrow();
  });
});

describe('the remembered branch name', () => {
  it('survives a later read, so a failed branch read does not delete the name', () => {
    const storage = stubStorage();
    writeStoredBranchName(storage, 'العاشر');
    expect(storage.data[BRANCH_NAME_STORAGE_KEY]).toBe('العاشر');
    expect(readStoredBranchName(storage)).toBe('العاشر');
  });

  it('is nothing when never written, and forgotten when written empty', () => {
    const storage = stubStorage();
    expect(readStoredBranchName(storage)).toBeNull();
    writeStoredBranchName(storage, '  ');
    expect(readStoredBranchName(storage)).toBeNull();
  });

  it('is never fatal when storage throws', () => {
    const broken: BranchStorage = {
      getItem: () => {
        throw new Error('denied');
      },
      setItem: () => {
        throw new Error('denied');
      },
      removeItem: () => {
        throw new Error('denied');
      },
    };
    expect(readStoredBranchName(broken)).toBeNull();
    expect(() => writeStoredBranchName(broken, 'العاشر')).not.toThrow();
  });
});
