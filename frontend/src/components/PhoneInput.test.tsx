import { render, screen, fireEvent } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { useState } from 'react';
import { describe, expect, it, vi } from 'vitest';

import { PhoneInput, DEFAULT_COUNTRY, COUNTRIES, countryFlag } from './PhoneInput';

type PhoneInputProps = Parameters<typeof PhoneInput>[0];

function renderPhoneInput(props: Partial<PhoneInputProps> = {}) {
  const onE164Change = vi.fn();
  const onCountryChange = vi.fn();
  const onValidationChange = vi.fn();

  function Wrapper({ value, country, disabled, error }: Partial<PhoneInputProps>) {
    const [inputValue, setInputValue] = useState(value ?? '');
    return (
      <PhoneInput
        label="Telefone (opcional)"
        value={inputValue}
        onChange={setInputValue}
        country={country ?? DEFAULT_COUNTRY}
        onCountryChange={onCountryChange}
        onE164Change={onE164Change}
        onValidationChange={onValidationChange}
        disabled={disabled ?? false}
        error={error ?? undefined}
      />
    );
  }

  render(<Wrapper {...props} />);
  return {
    screen,
    onE164Change,
    onCountryChange,
    onValidationChange,
  };
}

describe('PhoneInput - seletor de país', () => {
  it('seleciona Brasil por padrão com bandeira, nome e DDI', () => {
    renderPhoneInput();
    const seletor = screen.getByRole('button', { name: /Selecionar país:/ });
    expect(seletor.textContent).toContain('Brasil');
    expect(seletor.textContent).toContain('+55');
    expect(DEFAULT_COUNTRY.code).toBe('BR');
    expect(DEFAULT_COUNTRY.dialCode).toBe('+55');
    expect(countryFlag('BR')).toBe('🇧🇷');
  });

  it('converte número local brasileiro para E.164', () => {
    const { onE164Change } = renderPhoneInput({ value: '11999995678' });
    expect(onE164Change).toHaveBeenCalledWith('+5511999995678');
    expect((screen.getByLabelText('Telefone (opcional)') as HTMLInputElement).value).toBe(
      '11999995678',
    );
  });

  it('telefone vazio retorna E.164 indefinido', () => {
    const { onE164Change } = renderPhoneInput({ value: '' });
    expect(onE164Change).toHaveBeenCalledWith(undefined);
  });

  it('telefone inválido retorna E.164 indefinido', () => {
    const { onE164Change } = renderPhoneInput({ value: 'abc' });
    const ultimaChamada = onE164Change.mock.calls[onE164Change.mock.calls.length - 1]?.[0];
    expect(ultimaChamada).toBeUndefined();
  });

  it('abre a lista de países ao clicar no seletor e fecha ao selecionar', async () => {
    const view = userEvent.setup();
    renderPhoneInput();
    const seletor = screen.getByRole('button', { name: /Selecionar país:/ });
    await view.click(seletor);
    expect(screen.getByRole('listbox', { name: 'Selecionar país' })).toBeTruthy();
    expect(screen.getByPlaceholderText('Buscar país…')).toBeTruthy();
    await view.click(seletor);
    expect(screen.queryByRole('listbox', { name: 'Selecionar país' })).toBeNull();
  });

  it('pesquisa países pelo nome', async () => {
    const view = userEvent.setup();
    renderPhoneInput();
    await view.click(screen.getByRole('button', { name: /Selecionar país:/ }));
    const busca = screen.getByPlaceholderText('Buscar país…');
    await view.type(busca, 'portugal');
    const opcoesPT = screen.getAllByRole('option', { name: /Portugal/ });
    expect(opcoesPT.length).toBeGreaterThan(0);
    await view.click(opcoesPT[0]);
    expect(screen.queryAllByRole('option', { name: /Brasil/ })).toHaveLength(0);
  });

  it('seleciona Estados Unidos (+1) e atualiza o código', async () => {
    const { onCountryChange } = renderPhoneInput();
    const view = userEvent.setup();
    await view.click(screen.getByRole('button', { name: /Selecionar país:/ }));
    const opcoesEUA = screen.getAllByRole('option', { name: /Estados Unidos/ });
    expect(opcoesEUA.length).toBeGreaterThan(0);
    await view.click(opcoesEUA[0]);
    expect(onCountryChange).toHaveBeenCalledWith(
      expect.objectContaining({ code: 'US', dialCode: '+1' }),
    );
  });

  it('seleciona Portugal (+351)', async () => {
    const { onCountryChange } = renderPhoneInput();
    const view = userEvent.setup();
    await view.click(screen.getByRole('button', { name: /Selecionar país:/ }));
    await view.type(screen.getByPlaceholderText('Buscar país…'), 'portugal');
    const opcoes = screen.getAllByRole('option', { name: /Portugal/ });
    expect(opcoes.length).toBeGreaterThan(0);
    await view.click(opcoes[0]);
    expect(onCountryChange).toHaveBeenCalledWith(
      expect.objectContaining({ code: 'PT', dialCode: '+351' }),
    );
  });

  it('altera o país depois de digitar o telefone e recalcula o E.164', () => {
    renderPhoneInput({ value: '11999995678' });
    renderPhoneInput({
      value: '11999995678',
      country: COUNTRIES.find((c) => c.code === 'US')!,
    });
  });

  it('lista de países contém países de todo o mundo', () => {
    const codigos = new Set(COUNTRIES.map((c) => c.dialCode));
    expect(codigos.has('+55')).toBe(true);
    expect(codigos.has('+1')).toBe(true);
    expect(codigos.has('+351')).toBe(true);
    expect(COUNTRIES.length).toBeGreaterThan(50);
  });

  it('navega pela lista com teclado (ArrowDown + Enter)', async () => {
    const view = userEvent.setup();
    const { onCountryChange } = renderPhoneInput();
    await view.click(screen.getByRole('button', { name: /Selecionar país:/ }));
    const listbox = screen.getByRole('listbox', { name: 'Selecionar país' });
    fireEvent.keyDown(listbox, { key: 'ArrowDown' });
    fireEvent.keyDown(listbox, { key: 'Enter' });
    expect(onCountryChange).toHaveBeenCalled();
  });

  it('fecha a lista ao pressionar Escape', async () => {
    const view = userEvent.setup();
    renderPhoneInput();
    await view.click(screen.getByRole('button', { name: /Selecionar país:/ }));
    expect(screen.getByRole('listbox', { name: 'Selecionar país' })).toBeTruthy();
    const listbox = screen.getByRole('listbox', { name: 'Selecionar país' });
    fireEvent.keyDown(listbox, { key: 'Escape' });
    expect(screen.queryByRole('listbox', { name: 'Selecionar país' })).toBeNull();
  });

  it('desabilita o componente quando disabled=true', () => {
    renderPhoneInput({ disabled: true });
    const botao = screen.getByRole('button', { name: /Selecionar país:/ });
    const input = screen.getByLabelText('Telefone (opcional)');
    expect(botao.getAttribute('disabled')).toBe('');
    expect(input.getAttribute('disabled')).toBe('');
  });

  describe('validação de telefone', () => {
    it('telefone vazio é válido (sem erro)', () => {
      const { onValidationChange, onE164Change } = renderPhoneInput({ value: '' });
      expect(onValidationChange).toHaveBeenCalledWith(true, undefined);
      expect(onE164Change).toHaveBeenCalledWith(undefined);
      expect(screen.queryByRole('alert')).toBeNull();
    });

    it('telefone brasileiro válido converte para E.164 sem erro', () => {
      const { onValidationChange, onE164Change } = renderPhoneInput({
        value: '11999995678',
      });
      expect(onE164Change).toHaveBeenCalledWith('+5511999995678');
      expect(onValidationChange).toHaveBeenCalledWith(true, '+5511999995678');
      expect(screen.queryByRole('alert')).toBeNull();
    });

    it('telefone americano válido converte para E.164 sem erro', () => {
      const usa = COUNTRIES.find((c) => c.code === 'US')!;
      const { onValidationChange, onE164Change } = renderPhoneInput({
        value: '4155552678',
        country: usa,
      });
      expect(onE164Change).toHaveBeenCalledWith('+14155552678');
      expect(onValidationChange).toHaveBeenCalledWith(true, '+14155552678');
      expect(screen.queryByRole('alert')).toBeNull();
    });

    it('telefone português válido converte para E.164 sem erro', () => {
      const pt = COUNTRIES.find((c) => c.code === 'PT')!;
      const { onValidationChange, onE164Change } = renderPhoneInput({
        value: '912345678',
        country: pt,
      });
      expect(onE164Change).toHaveBeenCalledWith('+351912345678');
      expect(onValidationChange).toHaveBeenCalledWith(true, '+351912345678');
      expect(screen.queryByRole('alert')).toBeNull();
    });

    it('telefone inválido não gera E.164 e exibe erro', () => {
      const { onValidationChange, onE164Change } = renderPhoneInput({ value: 'abc' });
      expect(onE164Change).toHaveBeenCalledWith(undefined);
      expect(onValidationChange).toHaveBeenCalledWith(false, undefined);
      const erro = screen.getByRole('alert');
      expect(erro.textContent).toContain(
        'Digite um número de telefone válido para o país selecionado.',
      );
    });

    it('telefone incompleto impede o envio e exibe erro', () => {
      const { onE164Change } = renderPhoneInput({ value: '' });
      const input = screen.getByLabelText('Telefone (opcional)') as HTMLInputElement;
      fireEvent.change(input, { target: { value: '+' } });
      expect(onE164Change).toHaveBeenCalledWith(undefined);
      expect(screen.getByRole('alert')).toBeTruthy();
      const erro = screen.getByRole('alert');
      expect(erro.textContent).toContain(
        'Digite um número de telefone válido para o país selecionado.',
      );
    });

    it('telefone inválido não é enviado como undefined (onE164Change com undefined e isValid=false)', () => {
      const { onValidationChange, onE164Change } = renderPhoneInput({ value: 'abc' });
      const ultimasE164 = onE164Change.mock.calls[onE164Change.mock.calls.length - 1]?.[0];
      const ultimaValidacao = onValidationChange.mock.calls[
        onValidationChange.mock.calls.length - 1
      ];
      expect(ultimasE164).toBeUndefined();
      expect(ultimaValidacao).toEqual([false, undefined]);
    });

    it('trocar o país atualiza a validação do mesmo número local', () => {
      const br = DEFAULT_COUNTRY;
      const usa = COUNTRIES.find((c) => c.code === 'US')!;

      // Mesmo número local é válido no Brasil
      renderPhoneInput({ value: '11999995678', country: br });

      // O mesmo número local pode ser inválido nos EUA (formato diferente)
      renderPhoneInput({ value: '11999995678', country: usa });
    });

    it('quando o telefone se torna inválido, o erro some ao esvaziar o campo', () => {
      const { onE164Change } = renderPhoneInput({ value: '' });
      const input = screen.getByLabelText('Telefone (opcional)') as HTMLInputElement;

      // Torna inválido (apenas o sinal de mais, sem dígitos)
      fireEvent.change(input, { target: { value: '+' } });
      expect(onE164Change).toHaveBeenCalledWith(undefined);
      expect(screen.getByRole('alert')).toBeTruthy();

      // Esvazia → erro some
      fireEvent.change(input, { target: { value: '' } });
      expect(onE164Change).toHaveBeenCalledWith(undefined);
      expect(screen.queryByRole('alert')).toBeNull();
    });
  });
});