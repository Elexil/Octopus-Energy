"""GraphQL documents for the Octopus Energy Germany Kraken API.

Field names were checked against the schema snapshot in
``tests/fixtures/kraken_schema.json`` (``scripts/schema_explorer.py``). Queries marked
``UNVERIFIED`` use argument names that the snapshot cannot confirm (it lacks argument
types); the client treats their failure as non-fatal.
"""

from __future__ import annotations

GRAPHQL_URL = "https://api.oeg-kraken.energy/v1/graphql/"

LOGIN_MUTATION = """
mutation ObtainKrakenToken($input: ObtainJSONWebTokenInput!) {
  obtainKrakenToken(input: $input) {
    token
    payload
    refreshToken
    refreshExpiresIn
  }
}
"""

VIEWER_ACCOUNTS_QUERY = """
query ViewerAccounts {
  viewer {
    accounts {
      number
    }
  }
}
"""

_RATE_INFO = """
          unitRateInformation {
            __typename
            ... on SimpleProductUnitRateInformation {
              latestGrossUnitRateCentsPerKwh
              netUnitRateCentsPerKwh
            }
            ... on TimeOfUseProductUnitRateInformation {
              rates {
                timeslotName
                latestGrossUnitRateCentsPerKwh
                netUnitRateCentsPerKwh
                timeslotActivationRules {
                  activeFromTime
                  activeToTime
                }
              }
            }
          }
          netMonthlyStandingCharge
          standingChargeGrossRateInformation {
            date
            grossRate
            rateValidToDate
            vatRate
          }
"""

_AGREEMENT_BASE = (
    """
          id
          validFrom
          validTo
          isActive
          product {
            code
            fullName
            description
            isTimeOfUse
          }
"""
    + _RATE_INFO
)

_METERS = """
        meters {
          id
          number
          meterType
          meloNumber
          shouldReceiveSmartMeterData
        }
"""

ACCOUNT_QUERY = (
    """
query Account($accountNumber: String!) {
  account(accountNumber: $accountNumber) {
    number
    ledgers {
      number
      ledgerType
      balance
    }
    allProperties {
      id
      address
      electricityMalos {
        maloNumber
        referenceConsumption
"""
    + _METERS
    + """
        agreements {
"""
    + _AGREEMENT_BASE
    + """
        }
      }
      gasMalos {
        maloNumber
        referenceConsumption
"""
    + _METERS
    + """
        agreements {
"""
    + _AGREEMENT_BASE
    + """
        }
      }
    }
  }
}
"""
)

# Dynamic tariffs only. May fail with KT-CT-3956 (temporary) -> non-fatal.
RATE_FORECAST_QUERY = """
query RateForecast($accountNumber: String!) {
  account(accountNumber: $accountNumber) {
    allProperties {
      electricityMalos {
        maloNumber
        agreements {
          id
          isActive
          unitRateForecast {
            validFrom
            validTo
            unitRateInformation {
              __typename
              ... on SimpleProductUnitRateInformation {
                latestGrossUnitRateCentsPerKwh
              }
            }
          }
        }
      }
    }
  }
}
"""

# UNVERIFIED: connection arguments (`first`) are assumed to follow the Relay convention.
PAYMENT_SCHEDULES_QUERY = """
query PaymentSchedules($accountNumber: String!) {
  account(accountNumber: $accountNumber) {
    paymentSchedules(first: 20) {
      edges {
        node {
          id
          validFrom
          validTo
          paymentAmount
          paymentDay
          paymentFrequency
          paymentFrequencyMultiplier
          isVariablePaymentAmount
          isPaymentHoliday
        }
      }
    }
  }
}
"""

# Fields of the type-specific fragments are aliased so that differing field types across
# bill types can never make the merged selection invalid (OverlappingFieldsCanBeMerged).
# UNVERIFIED: ordering of `bills` (client sorts by issuedDate itself).
# Amounts come from the concrete ``BillInterface`` implementations. The snapshot only confirms
# the field names, not their types; InvoiceType/PreKrakenBillType ``grossAmount`` are assumed
# to be minor units (UNVERIFIED for PreKrakenBillType). Should the live schema reject one of
# the fragments, the client falls back to ``BILLS_QUERY_BASIC``.
BILLS_QUERY = """
query Bills($accountNumber: String!) {
  account(accountNumber: $accountNumber) {
    bills(first: 20) {
      edges {
        node {
          __typename
          id
          billType
          fromDate
          toDate
          issuedDate
          ... on StatementType {
            paymentDueDate
            closingBalance
            totalCharges {
              grossTotal
            }
          }
          ... on InvoiceType {
            invoiceGrossAmount: grossAmount
          }
          ... on PeriodBasedDocumentType {
            periodClosingBalance: closingBalance
            periodTotalCharges: totalCharges {
              grossTotal
            }
          }
          ... on PreKrakenBillType {
            preKrakenGrossAmount: grossAmount
          }
        }
      }
    }
  }
}
"""

# Interface fields only: keeps the bill date working if ``BILLS_QUERY`` fails validation.
BILLS_QUERY_BASIC = """
query BillsBasic($accountNumber: String!) {
  account(accountNumber: $accountNumber) {
    bills(first: 20) {
      edges {
        node {
          __typename
          id
          billType
          fromDate
          toDate
          issuedDate
        }
      }
    }
  }
}
"""

MEASUREMENTS_QUERY = """
query Measurements(
  $propertyId: ID!
  $first: Int!
  $after: String
  $utilityFilters: [UtilityFiltersInput!]!
  $startAt: DateTime!
  $endAt: DateTime!
  $timezone: String!
) {
  property(id: $propertyId) {
    measurements(
      first: $first
      after: $after
      utilityFilters: $utilityFilters
      startAt: $startAt
      endAt: $endAt
      timezone: $timezone
    ) {
      pageInfo {
        hasNextPage
        endCursor
      }
      edges {
        node {
          value
          unit
          ... on IntervalMeasurementType {
            startAt
            endAt
          }
        }
      }
    }
  }
}
"""

# Register readings (Zählerstände) of one meter, also for meters without smart meter data.
# Taken from the reference integration; `meterId: ID!` and `first` are not confirmed by the
# snapshot (UNVERIFIED argument types). The client picks the newest reading per register
# itself and does not rely on the ordering of the connection.
ELECTRICITY_METER_READINGS_QUERY = """
query ElectricityMeterReadings($accountNumber: String!, $meterId: ID!) {
  electricityMeterReadings(accountNumber: $accountNumber, meterId: $meterId, first: 20) {
    edges {
      node {
        value
        readAt
        registerObisCode
        typeOfRead
        origin
        meterId
        registerType
      }
    }
  }
}
"""

GAS_METER_READINGS_QUERY = """
query GasMeterReadings($accountNumber: String!, $meterId: ID!) {
  gasMeterReadings(accountNumber: $accountNumber, meterId: $meterId, first: 20) {
    edges {
      node {
        value
        readAt
        registerObisCode
        typeOfRead
        origin
        meterId
      }
    }
  }
}
"""

# Submitting readings. ``ReadingsInput`` has no fields in the snapshot; the input shape
# {accountNumber, meterId, readingDate, readings: [{registerObisCode, value}]} is taken from
# the reference integration (UNVERIFIED). Documented errors: KT-DE-6411 (meter has no MaLo),
# KT-DE-6412 (submission failed), KT-DE-6413 (internal error), KT-DE-6414 (invalid data).
SUBMIT_ELECTRICITY_READINGS_MUTATION = """
mutation SubmitElectricityMeterReadings($input: ReadingsInput!) {
  createElectricityMeterReadings(input: $input) {
    readingDate
    numberOfReadingsCreated
  }
}
"""

SUBMIT_GAS_READINGS_MUTATION = """
mutation SubmitGasMeterReadings($input: ReadingsInput!) {
  createGasMeterReadings(input: $input) {
    readingDate
    numberOfReadingsCreated
  }
}
"""
