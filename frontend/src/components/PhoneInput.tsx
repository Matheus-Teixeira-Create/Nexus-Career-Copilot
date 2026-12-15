import { useCallback, useEffect, useMemo, useRef, useState, type KeyboardEvent, type ChangeEvent } from 'react';

import { parsePhoneNumber, type CountryCode } from 'libphonenumber-js';

import { Country, DEFAULT_COUNTRY, countryFlag, COUNTRIES } from '../data/countries';

export interface PhoneInputProps {
  label?: string;
  value: string;
  onChange: (value: string) => void;
  country: Country;
  onCountryChange: (country: Country) => void;
  disabled?: boolean;
  error?: string;
  inputId?: string;
  /** Callback quando o número normalizado em E.164 muda (undefined se vazio/inválido). */
  onE164Change?: (e164: string | undefined) => void;
  /** Callback quando a validade do telefone muda (isValid, e164). */
  onValidationChange?: (isValid: boolean, e164: string | undefined) => void;
}

export function PhoneInput({
  label = 'Telefone',
  value,
  onChange,
  country = DEFAULT_COUNTRY,
  onCountryChange,
  disabled = false,
  error,
  inputId,
  onE164Change,
  onValidationChange,
}: PhoneInputProps) {
  const [open, setOpen] = useState(false);
  const [search, setSearch] = useState('');
  const [highlighted, setHighlighted] = useState(-1);
  const [focused, setFocused] = useState(false);

  const containerRef = useRef<HTMLDivElement>(null);
  const buttonRef = useRef<HTMLButtonElement>(null);
  const inputRef = useRef<HTMLInputElement>(null);
  const listRef = useRef<HTMLDivElement>(null);

  const filtered = useMemo(
    () =>
      COUNTRIES.filter(
        (c) =>
          c.name.toLocaleLowerCase('pt-BR').includes(search.toLocaleLowerCase('pt-BR')) ||
          c.dialCode.includes(search),
      ),
    [search],
  );

  const e164 = useMemo(() => {
    if (!value.trim()) return undefined;
    try {
      const parsed = parsePhoneNumber(value, country.code as CountryCode);
      return parsed?.format('E.164');
    } catch {
      return undefined;
    }
  }, [value, country.code]);

  /** Vazio é válido (sem telefone). Preenchido só é válido se converter para E.164. */
  const isValid = useMemo(() => {
    if (!value.trim()) return true;
    return e164 !== undefined;
  }, [value, e164]);

  /** Mensagem de erro exibida quando preenchido e inválido, sem prop de erro externo. */
  const internalError = useMemo(() => {
    if (!value.trim() || isValid) return undefined;
    return 'Digite um número de telefone válido para o país selecionado.';
  }, [value, isValid]);

  const errorExibido = error ?? internalError;

  useEffect(() => {
    if (onE164Change) onE164Change(e164);
    if (onValidationChange) onValidationChange(isValid, e164);
  }, [e164, isValid, onE164Change, onValidationChange]);

  const inputIdFinal = inputId ?? 'phone-input';

  useEffect(() => {
    function onClickOutside(event: MouseEvent) {
      if (open && containerRef.current && !containerRef.current.contains(event.target as Node)) {
        setOpen(false);
      }
    }
    document.addEventListener('mousedown', onClickOutside);
    return () => document.removeEventListener('mousedown', onClickOutside);
  }, [open]);

  useEffect(() => {
    return () => {
      setOpen(false);
    };
  }, []);

  const toggle = useCallback(() => {
    if (disabled) return;
    setOpen((prev) => !prev);
    if (!open) {
      setSearch('');
      setHighlighted(-1);
    }
  }, [disabled, open]);

  const close = useCallback(() => {
    setOpen(false);
    setSearch('');
    setHighlighted(-1);
  }, []);

  const selectCountry = useCallback(
    (c: Country) => {
      onCountryChange(c);
      close();
      buttonRef.current?.focus();
    },
    [onCountryChange, close],
  );

  const onKeyDown = useCallback(
    (event: KeyboardEvent<HTMLDivElement>) => {
      if (!open) return;
      if (event.key === 'Escape') {
        event.preventDefault();
        close();
        return;
      }
      if (event.key === 'ArrowDown') {
        event.preventDefault();
        setHighlighted((prev) => Math.min(prev + 1, filtered.length - 1));
        return;
      }
      if (event.key === 'ArrowUp') {
        event.preventDefault();
        setHighlighted((prev) => Math.max(prev - 1, 0));
        return;
      }
      if (event.key === 'Enter') {
        event.preventDefault();
        if (highlighted >= 0 && highlighted < filtered.length) {
          selectCountry(filtered[highlighted]);
        }
        return;
      }
    },
    [open, filtered, highlighted, selectCountry, close],
  );

  const onSearchChange = useCallback((event: ChangeEvent<HTMLInputElement>) => {
    setSearch(event.target.value);
    setHighlighted(-1);
  }, []);

  const onInputChange = useCallback((event: ChangeEvent<HTMLInputElement>) => {
    onChange(event.target.value);
  }, [onChange]);

  const onInputBlur = useCallback(() => {
    setFocused(false);
  }, []);

  const onInputFocus = useCallback(() => {
    setFocused(true);
  }, []);

  useEffect(() => {
    if (!open || highlighted < 0) return;
    const list = listRef.current;
    if (!list) return;
    const item = list.querySelectorAll<HTMLLIElement>('[role="option"]')[highlighted];
    if (!item) return;
    const listRect = list.getBoundingClientRect();
    const itemRect = item.getBoundingClientRect();
    if (itemRect.top < listRect.top) {
      list.scrollTop -= listRect.top - itemRect.top;
    } else if (itemRect.bottom > listRect.bottom) {
      list.scrollTop += itemRect.bottom - listRect.bottom;
    }
  }, [open, highlighted]);

  return (
    <div
      ref={containerRef}
      className={`phone-input${errorExibido ? ' phone-input--error' : ''}${focused ? ' phone-input--focused' : ''}`}
    >
      {label && (
        <label className="phone-input__label" htmlFor={inputIdFinal}>
          {label}
        </label>
      )}

      <div className="phone-input__wrapper">
        <button
          ref={buttonRef}
          type="button"
          className="country-selector"
          aria-label={`Selecionar país: ${country.name} (${country.dialCode})`}
          aria-expanded={open}
          aria-haspopup="listbox"
          onClick={toggle}
          onKeyDown={(event) => {
            if (event.key === 'Enter' || event.key === ' ') {
              event.preventDefault();
              toggle();
            }
          }}
          disabled={disabled}
        >
          <span className="country-selector__flag" aria-hidden="true">
            {countryFlag(country.code)}
          </span>
          <span className="country-selector__name">{country.name}</span>
          <span className="country-selector__code">{country.dialCode}</span>
          <span className="country-selector__arrow" aria-hidden="true">
            {open ? '▴' : '▾'}
          </span>
        </button>

        <input
          ref={inputRef}
          id={inputIdFinal}
          type="tel"
          inputMode="tel"
          autoComplete="tel"
          autoCapitalize="none"
          spellCheck={false}
          className="phone-input__number"
          value={value}
          onChange={onInputChange}
          onFocus={onInputFocus}
          onBlur={onInputBlur}
          placeholder="Número local"
          disabled={disabled}
          aria-invalid={errorExibido ? 'true' : 'false'}
          aria-required={label?.includes('obrigatório') ? 'true' : 'false'}
        />
      </div>

      {open && (
        <div
          className="country-list"
          role="listbox"
          aria-label="Selecionar país"
          ref={listRef}
          onKeyDown={onKeyDown}
        >
          <div className="country-list__search">
            <span aria-hidden="true">🔍</span>
            <input
              type="search"
              value={search}
              onChange={onSearchChange}
              placeholder="Buscar país…"
              autoComplete="off"
              spellCheck={false}
              className="country-list__search-input"
            />
          </div>
          <ul className="country-list__options" role="presentation">
            {filtered.map((c, index) => {
              const isSelected = c.code === country.code;
              return (
                <li
                  key={c.code}
                  role="option"
                  aria-selected={isSelected}
                  className={`country-list__option${isSelected ? ' country-list__option--selected' : ''}${
                    highlighted === index ? ' country-list__option--highlighted' : ''
                  }`}
                  onClick={() => selectCountry(c)}
                  onMouseEnter={() => setHighlighted(index)}
                >
                  <span className="country-list__flag" aria-hidden="true">
                    {countryFlag(c.code)}
                  </span>
                  <span className="country-list__name">{c.name}</span>
                  <span className="country-list__code">{c.dialCode}</span>
                </li>
              );
            })}
            {filtered.length === 0 && (
              <li className="country-list__empty" role="option" aria-disabled="true">
                Nenhum país encontrado.
              </li>
            )}
          </ul>
        </div>
      )}

      {errorExibido && <p className="phone-input__error" role="alert">{errorExibido}</p>}
    </div>
  );
}

export { DEFAULT_COUNTRY, COUNTRIES, countryFlag };
export type { Country };
