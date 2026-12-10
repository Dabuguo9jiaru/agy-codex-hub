'use strict';

exports.connect = async () => ({
  async rpc(method) {
    if (method === 'GetAllCascadeTrajectories') {
      return { trajectorySummaries: {
        'private-protocol-trajectory': {
          status: 'CASCADE_RUN_STATUS_IDLE', lastModifiedTime: new Date().toISOString(), stepCount: 2
        }
      } };
    }
    if (method === 'GetCascadeTrajectorySteps') {
      return { steps: [
        { userInput: { text: 'private-protocol-conversation' } },
        {
          metadata: { createdAt: new Date(Date.now() - 1000).toISOString() },
          errorMessage: { error: { modelErrorMessage: 'Gemini quota exceeded private-protocol-error' } }
        }
      ] };
    }
    if (method === 'GetUserStatus') return { userStatus: { email: 'first@example.test' } };
    throw new Error('Unexpected fixture method');
  }
});
