# Meridian Wealth Copilot

Copiloto de inversión patrimonial para Meridian, construido sobre **IBM watsonx
Orchestrate** (agentes nativos orquestados) con un componente de cálculo
determinístico de KYC hospedado en **Langflow** (expuesto como MCP Server).

## Arquitectura

El sistema es un orquestador (`Meridian_Wealth_Agent`) que conduce al cliente
por un flujo lineal de tres pasos, encadenando la salida de cada colaborador
como entrada del siguiente mediante un bloque de texto estandarizado
(`===PERFIL_FINANCIERO===`):

```
Usuario
  │
  ▼
Meridian Wealth Agent (orquestador)
  │
  ├─ 1. Get_User_Info_KYC_MCP        (onboarding / KYC)
  │       │
  │       └─ tool MCP → Langflow: KYC Profile Calculator
  │           (valida, normaliza, calcula edad / perfil_riesgo / nivel_ingreso)
  │
  ├─ 2. Meridian_Wealth_Proposal_Generator   (propuesta patrimonial)
  │
  └─ 3. Meridian_Investment_Advisor          (recomendación de fondos)
          └─ knowledge base: Meridian_Investment_Funds_Dataset
```

Cada paso requiere confirmación explícita del usuario antes de avanzar al
siguiente; el orquestador nunca recolecta datos, genera propuestas ni
recomienda fondos por sí mismo.

### Por qué el cálculo de KYC vive en Langflow

La primera versión de este onboarding (`onboarding_kyc_flow`, un Agentic
Workflow nativo de watsonx Orchestrate con Script Nodes) quedó bloqueada por
un bug de plataforma en el sandbox de Script Nodes: los módulos de
fecha/tiempo estaban restringidos, lo que producía `edad=0` de forma
sistemática (caso reportado a soporte de IBM).

Mientras se resolvía, se usó un workaround temporal (`Get_User_Info_Workaround_TEMP`)
que le pedía al propio LLM calcular edad, perfil de riesgo y nivel de ingreso
en el prompt — sin garantías de determinismo.

La solución definitiva mueve ese cálculo a un **componente Python
determinístico en Langflow** (`Langflow/kyc_profile_calculator.py`), expuesto
como servidor MCP y consumido por el agente `Get_User_Info_KYC_MCP` como el
tool `langflow_kyc_mcp:meridian_kyc`. Esto elimina tanto el bug de plataforma
como la falta de determinismo del workaround.

## Estructura del repositorio

```
export_wealth_agent/          Paquete de exportación del orquestador y sus 3 colaboradores nativos
  meridian_wealth_agent/
    agents/native/
      Meridian_Wealth_Agent_8896CD.yaml              Orquestador
      Get_User_Info_KYC_MCP.yaml                      Onboarding / KYC (usa el tool MCP de Langflow)
      Meridian_Wealth_Proposal_Generator_2366DB.yaml  Generador de propuesta patrimonial
      Meridian_Investment_Advisor_5784BL.yaml         Recomendador de fondos
    knowledge_bases/
      Meridian_Investment_Funds_Dataset_0233Td.yaml   Catálogo de fondos Meridian

export_investment_advisor/    Export standalone del agente Investment Advisor + su knowledge base
export_proposal_generator/    Export standalone del agente Wealth Proposal Generator

Langflow/
  kyc_profile_calculator.py   Componente custom de Langflow: valida, normaliza y calcula el perfil KYC
  test_kyc_agent.yaml         Agente de prueba en watsonx Orchestrate para validar el tool MCP en aislamiento
```

`export_investment_advisor/` y `export_proposal_generator/` contienen agentes
idénticos a los empaquetados dentro de `export_wealth_agent/`; se conservan
como exports standalone por si se necesita importar/actualizar esos agentes
de forma individual en watsonx Orchestrate sin tocar el resto del bundle.

## Requisitos

- Instancia de **IBM watsonx Orchestrate** con acceso al ADK / import de agentes nativos.
- Instancia de **Langflow** (o Langflow Desktop/Code Engine) para hospedar `KYCProfileCalculator` como MCP Server.
- LLM configurado en los agentes: `groq/openai/gpt-oss-120b` (ajustar según el proveedor disponible en tu instancia).

## Despliegue

### 1. Componente KYC en Langflow

1. Importa `Langflow/kyc_profile_calculator.py` como componente custom en tu flow.
2. Conéctalo como par Chat Input → `KYCProfileCalculator` → Chat Output.
3. Expón el flow como **MCP Server**; el tool resultante debe quedar accesible como `langflow_kyc_mcp:meridian_kyc` desde watsonx Orchestrate.
4. (Opcional) Usa `Langflow/test_kyc_agent.yaml` para importar un agente de prueba en watsonx Orchestrate y validar el tool en aislamiento antes de conectarlo al flujo completo.

### 2. Agentes en watsonx Orchestrate

Importa el bundle completo:

```bash
orchestrate agents import -f export_wealth_agent/meridian_wealth_agent
```

O importa los agentes standalone individualmente si solo necesitas actualizar uno:

```bash
orchestrate agents import -f export_investment_advisor/meridian_investment_advisor
orchestrate agents import -f export_proposal_generator/meridian_wealth_proposal_generator
```

Verifica que el agente `Get_User_Info_KYC_MCP` tenga acceso al tool
`langflow_kyc_mcp:meridian_kyc` una vez importado (se conecta como tool MCP
externo, no viaja empaquetado en el YAML).

## Contrato del bloque PERFIL_FINANCIERO

Formato de intercambio entre agentes (interno, nunca se muestra al usuario final):

```
===PERFIL_FINANCIERO===
nombre: <string>
edad: <int>
ingresos_mensuales_mxn: <float>
horizonte: corto|mediano|largo
objetivo: liquidez|crecimiento|retiro
moneda_preferida: MXN
perfil_riesgo: Conservador|Moderado|Agresivo
nivel_ingreso: Bajo|Medio|Alto
===FIN_PERFIL===
```

## Gaps de negocio conocidos

- `Get_User_Info_KYC_MCP` no registra al usuario en el backend
  (`crear_datos_usuario`) — pendiente de integración.
- El estado `Ciudad de México` no está soportado en la validación de
  `estado_nacimiento` (bug de enum documentado en el handoff del proyecto;
  no se hacen mapeos automáticos hacia otro estado).
